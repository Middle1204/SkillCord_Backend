"""12/21 점검에서 찾은 AI 엔진 문제 수정 테스트 (fix/ai-engine-validation)."""

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

BACKEND_ROOT = Path(__file__).resolve().parents[2]

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.recommender import detect_repeated_patterns, recommend_personal
from ai_engine.skill_generator import (
    DEFAULT_CATEGORY,
    DEFAULT_NAME,
    SkillGenerationError,
    _parse_draft,
    generate_skill,
)
from ai_engine.skill_validator import (
    ERROR_INVALID_ARGS,
    ERROR_TOO_MANY_STEPS,
    MAX_STEPS,
    WARNING_PLACEHOLDER,
    WARNING_RISK_ADJUSTED,
    check_skill_for_publish,
    find_step_errors,
    validate_skill,
)
from ai_engine.tests.test_skill_generator import _fake_openai


def _step(order, tool, **args):
    return {'order': order, 'tool': tool, 'args': args}


def _codes(errors):
    return [code for code, _ in errors]


class SafetyRuleTests(unittest.TestCase):
    """1순위: 위험한 대상 지정과 단계 수 제한."""

    def test_kick_all_members_is_rejected(self):
        errors = find_step_errors([_step(1, 'get_members'), _step(2, 'kick_member')])
        self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS])
        self.assertIn('서버 전체 멤버', errors[0][1])

    def test_ban_and_remove_role_on_all_members_are_rejected(self):
        for tool, extra in (('ban_member', {}), ('remove_role', {'role_name': '인증'})):
            errors = find_step_errors([_step(1, 'get_members'), _step(2, tool, **extra)])
            self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS], tool)

    def test_narrowed_targets_are_allowed(self):
        self.assertEqual(find_step_errors([_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'kick_member')]), [])
        self.assertEqual(
            find_step_errors([_step(1, 'get_members'), _step(2, 'filter_members_by_join_date', before='2026-01-01'), _step(3, 'kick_member')]),
            [],
        )

    def test_assign_role_to_all_members_is_allowed(self):
        # 역할 부여는 되돌릴 수 있는 변경이라 전체 대상도 허용한다
        self.assertEqual(find_step_errors([_step(1, 'get_members'), _step(2, 'assign_role', role_name='공지')]), [])

    def test_target_tool_without_member_source_is_rejected(self):
        for first in (_step(1, 'get_roles'), _step(1, 'send_channel_message', content='안내')):
            errors = find_step_errors([first, _step(2, 'assign_role', role_name='인증')])
            self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS])
            self.assertIn('앞 단계에서 멤버를 먼저 조회', errors[0][1])

    def test_explicit_user_id_needs_no_member_source(self):
        self.assertEqual(find_step_errors([_step(1, 'kick_member', user_id='대상멤버ID')]), [])

    def test_member_source_follows_order_not_list_position(self):
        steps = [_step(2, 'kick_member'), _step(1, 'get_members_by_role', role_name='신입')]
        self.assertEqual(find_step_errors(steps), [])

    def test_too_many_steps(self):
        steps = [_step(i, 'get_roles') for i in range(1, MAX_STEPS + 2)]
        self.assertEqual(_codes(find_step_errors(steps)), [ERROR_TOO_MANY_STEPS])

    def test_approval_steps_do_not_count_toward_limit(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입')]
        steps += [_step(i, 'get_roles') for i in range(2, MAX_STEPS)]
        steps += [_step(MAX_STEPS, 'request_user_approval', action='kick_member'), _step(MAX_STEPS + 1, 'kick_member')]
        self.assertEqual(find_step_errors(steps), [])

    def test_join_date_needs_valid_date(self):
        for args in ({}, {'before': '어제'}, {'after': '2026/01/01'}):
            errors = find_step_errors([_step(1, 'filter_members_by_join_date', **args)])
            self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS], args)
        self.assertEqual(find_step_errors([_step(1, 'filter_members_by_join_date', after='2026-12-01')]), [])

    def test_fixture_executable_skills_still_valid(self):
        with open(BACKEND_ROOT / 'skills/fixtures/skills.json', encoding='utf-8') as f:
            data = json.load(f)
        executable = [x['fields'] for x in data if x['model'] == 'skills.skill' and x['fields']['steps']]
        self.assertEqual(len(executable), 15)  # 12/21 데이터 브랜치에서 3개 추가 (roleinfo, nummembers, role_all)
        for skill in executable:
            self.assertTrue(validate_skill({'steps': skill['steps']}).is_valid, skill['name'])


class GeneratorResponseTests(unittest.TestCase):
    """2순위: LLM 응답 처리."""

    OK = {
        'name': 'list_members', 'description': '멤버 조회', 'category_slug': 'utility',
        'tags': ['조회'], 'steps': [{'order': 1, 'tool': 'get_members', 'args': {}}],
    }

    def _generate(self, *contents):
        module, calls = _fake_openai(list(contents))
        with mock.patch.dict(sys.modules, {'openai': module}):
            draft = generate_skill(user_prompt='멤버 보여줘', allowed_tools=ALLOWED_TOOLS, api_key='k')
        return draft, calls

    def test_parse_code_fence_and_extra_text(self):
        body = json.dumps(self.OK, ensure_ascii=False)
        self.assertEqual(_parse_draft(f'```json\n{body}\n```')['name'], 'list_members')
        self.assertEqual(_parse_draft(f'```\n{body}\n```')['name'], 'list_members')
        self.assertEqual(_parse_draft(f'결과입니다:\n{body}\n끝')['name'], 'list_members')
        self.assertIsNone(_parse_draft('```json\n[1, 2]\n```'))

    def test_code_fence_response_uses_one_call(self):
        draft, calls = self._generate('```json\n' + json.dumps(self.OK) + '\n```')
        self.assertEqual(len(calls), 1)
        self.assertEqual(draft['token_usage'], 10)

    def test_name_category_description_are_normalized(self):
        raw = {**self.OK, 'name': '멤버 조회 Skill!', 'category_slug': 'game', 'description': ''}
        draft, _ = self._generate(json.dumps(raw, ensure_ascii=False))
        self.assertEqual(draft['name'], 'skill')
        self.assertEqual(draft['category_slug'], DEFAULT_CATEGORY)
        self.assertEqual(draft['description'], '멤버 보여줘')

        draft, _ = self._generate(json.dumps({**self.OK, 'name': None}))
        self.assertEqual(draft['name'], DEFAULT_NAME)

    def test_missing_order_is_numbered(self):
        raw = {**self.OK, 'steps': [
            {'tool': 'get_members', 'args': {}},
            {'tool': 'send_channel_message', 'args': {'summary': True}},
        ]}
        draft, _ = self._generate(json.dumps(raw))
        self.assertEqual([s['order'] for s in draft['steps']], [1, 2])
        self.assertTrue(check_skill_for_publish({**draft, 'required_tools': [], 'risk_level': 'medium'})['ok'])

    def test_kick_all_members_is_regenerated(self):
        bad = {**self.OK, 'steps': [{'order': 1, 'tool': 'get_members', 'args': {}}, {'order': 2, 'tool': 'kick_member', 'args': {}}]}
        good = {**self.OK, 'steps': [{'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '신입'}},
                                     {'order': 2, 'tool': 'kick_member', 'args': {}}]}
        draft, calls = self._generate(json.dumps(bad), json.dumps(good, ensure_ascii=False))
        self.assertEqual(len(calls), 2)
        self.assertIn('서버 전체 멤버', calls[1]['messages'][-1]['content'])
        self.assertEqual(draft['steps'][0]['tool'], 'get_members_by_role')

    def test_too_many_steps_error(self):
        raw = {**self.OK, 'steps': [{'order': i, 'tool': 'get_roles', 'args': {}} for i in range(1, 13)]}
        with self.assertRaises(SkillGenerationError) as ctx:
            self._generate(json.dumps(raw), json.dumps(raw))
        self.assertEqual(ctx.exception.code, ERROR_TOO_MANY_STEPS)


class PublishWarningTests(unittest.TestCase):
    """3순위: 공개 전 검증 경고 문구."""

    def test_read_only_skill_without_risk_gets_neutral_message(self):
        result = check_skill_for_publish({'steps': [_step(1, 'get_roles')]})
        risk = [w for w in result['warnings'] if w['code'] == WARNING_RISK_ADJUSTED]
        self.assertEqual(len(risk), 1)
        self.assertNotIn('위험한 작업', risk[0]['message'])

    def test_approval_insert_keeps_danger_message(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'kick_member')]
        result = check_skill_for_publish({'steps': steps, 'required_tools': [], 'risk_level': 'high'})
        risk = [w for w in result['warnings'] if w['code'] == WARNING_RISK_ADJUSTED]
        self.assertIn('승인 단계', risk[0]['message'])

    def test_placeholder_warning(self):
        steps = [_step(1, 'get_members_by_role', role_name='대상역할')]
        result = check_skill_for_publish({'steps': steps, 'required_tools': ['get_members_by_role'], 'risk_level': 'low'})
        self.assertTrue(result['ok'])
        placeholder = [w for w in result['warnings'] if w['code'] == WARNING_PLACEHOLDER]
        self.assertEqual(placeholder[0]['items'], [{'order': 1, 'arg': 'role_name', 'value': '대상역할'}])


class RecommenderFixTests(unittest.TestCase):
    """3순위: 추천 이유 표기와 패턴 감지 시간 처리."""

    def test_personal_reason_uses_korean_category_name(self):
        candidates = [{'id': 1, 'name': 'kick', 'description': 'Kick', 'category_slug': 'moderation',
                       'required_tools': [], 'risk_level': 'high', 'avg_rating': 0.0, 'use_count': 0}]
        recs = recommend_personal(['moderation'], [], [], candidates)
        self.assertIn('모더레이션', recs[0]['reason'])
        self.assertNotIn("'moderation'", recs[0]['reason'])

    def test_pattern_handles_naive_and_aware_times(self):
        now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        seq = ['get_members_by_role', 'kick_member', 'request_user_approval']
        logs = [
            {'tool_sequence': seq, 'created_at': datetime(2026, 12, 20, 9), 'status': 'success'},
            {'tool_sequence': seq, 'created_at': (now - timedelta(days=1)).isoformat(), 'status': 'success'},
            {'tool_sequence': seq, 'created_at': now - timedelta(days=2), 'status': 'success'},
        ]
        self.assertEqual(detect_repeated_patterns(logs, [], now)[0]['count'], 3)
        naive_now = datetime(2026, 12, 21, 12)
        self.assertEqual(detect_repeated_patterns(logs, [], naive_now)[0]['count'], 3)

    def test_pattern_ignores_bad_time_string(self):
        now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        logs = [{'tool_sequence': ['get_roles'], 'created_at': '어제', 'status': 'success'}] * 3
        self.assertEqual(detect_repeated_patterns(logs, [], now), [])


if __name__ == '__main__':
    unittest.main()


class LiveTestFollowUpTests(unittest.TestCase):
    """GMS 실제 호출 결과(12/21 16:00)에서 나온 문제 수정 테스트."""

    def test_invented_channel_text_is_rejected(self):
        for value in ('대상채널', '공지채널ID'):
            errors = find_step_errors([_step(1, 'send_channel_message', channel_id=value, content='안녕')])
            self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS], value)
            self.assertIn('비워 두어야', errors[0][1])

    def test_numeric_empty_and_known_placeholder_ids_are_allowed(self):
        for value in ('', '123456789012345678', '대상채널ID'):
            self.assertEqual(find_step_errors([_step(1, 'send_channel_message', channel_id=value, content='안녕')]), [], value)
        self.assertEqual(find_step_errors([_step(1, 'kick_member', user_id='대상멤버ID')]), [])

    def test_template_variable_in_content_is_rejected(self):
        errors = find_step_errors([_step(1, 'get_members'), _step(2, 'send_channel_message', content='멤버 수: {멤버 수}', summary=True)])
        self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS])
        self.assertIn('{멤버 수}', errors[0][1])

    def test_empty_steps_is_retried_once(self):
        empty = json.dumps({'name': 'x', 'steps': []})
        good = json.dumps({'name': 'show_roles', 'description': '역할 목록', 'category_slug': 'utility', 'tags': ['역할'],
                           'steps': [{'order': 1, 'tool': 'get_roles', 'args': {}},
                                     {'order': 2, 'tool': 'send_channel_message', 'args': {'summary': True}}]})
        module, calls = _fake_openai([empty, good])
        with mock.patch.dict(sys.modules, {'openai': module}):
            draft = generate_skill(user_prompt='역할 목록 보여줘', allowed_tools=ALLOWED_TOOLS, api_key='k')
        self.assertEqual(len(calls), 2)
        self.assertIn('steps가 비어 있습니다', calls[1]['messages'][-1]['content'])
        self.assertEqual([s['tool'] for s in draft['steps']], ['get_roles', 'send_channel_message'])

    def test_empty_steps_twice_raises_empty_steps(self):
        empty = json.dumps({'name': 'x', 'steps': []})
        module, _ = _fake_openai([empty, empty])
        with mock.patch.dict(sys.modules, {'openai': module}):
            with self.assertRaises(SkillGenerationError) as ctx:
                generate_skill(user_prompt='역할 목록 보여줘', allowed_tools=ALLOWED_TOOLS, api_key='k')
        self.assertEqual(ctx.exception.code, 'EMPTY_STEPS')

    def test_prompt_has_new_rules(self):
        with open(BACKEND_ROOT / 'ai_engine/prompts/skill_system.txt', encoding='utf-8') as f:
            prompt = f.read()
        for phrase in ('"승인이 필요하다"는 이유로', 'channel_id는 비워 두세요', '중괄호 변수', '"모든 멤버"'):
            self.assertIn(phrase, prompt)


class LiveTestRound2Tests(unittest.TestCase):
    """GMS 실제 호출 2차(12/21 16:11)에서 나온 문제 수정 테스트."""

    def test_role_lookup_after_join_filter_overwrites_targets(self):
        steps = [_step(1, 'filter_members_by_join_date', after='2026-12-01'),
                 _step(2, 'get_members_by_role', role_name='인증'),
                 _step(3, 'assign_role', role_name='인증')]
        errors = find_step_errors(steps)
        self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS])
        self.assertIn('덮어씁니다', errors[0][1])

    def test_filter_after_role_lookup_is_allowed(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'),
                 _step(2, 'filter_members_by_join_date', after='2026-12-01'),
                 _step(3, 'assign_role', role_name='인증')]
        self.assertEqual(find_step_errors(steps), [])

    def test_new_member_list_after_use_is_allowed(self):
        steps = [_step(1, 'get_members_by_role', role_name='A'), _step(2, 'assign_role', role_name='B'),
                 _step(3, 'get_members_by_role', role_name='C'), _step(4, 'assign_role', role_name='D')]
        self.assertEqual(find_step_errors(steps), [])

    def test_new_member_list_after_summary_message_is_allowed(self):
        steps = [
            _step(1, 'get_members', limit=10),
            _step(2, 'send_channel_message', summary=True),
            _step(3, 'get_members_by_role', role_name='신입'),
            _step(4, 'assign_role', role_name='인증'),
        ]
        self.assertEqual(find_step_errors(steps), [])

    def test_second_list_after_summary_is_allowed(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'send_channel_message', summary=True),
                 _step(3, 'get_members_by_role', role_name='인증'), _step(4, 'send_channel_message', summary=True)]
        self.assertEqual(find_step_errors(steps), [])

    def test_kick_after_narrowed_list_is_replaced_is_rejected(self):
        # 12월 가입한 신입만 고른 뒤 요약하고 다시 조회하면 신입 전체가 강퇴 대상이 된다
        steps = [_step(1, 'get_members_by_role', role_name='신입'),
                 _step(2, 'filter_members_by_join_date', after='2026-12-01'),
                 _step(3, 'send_channel_message', summary=True),
                 _step(4, 'get_members_by_role', role_name='신입'), _step(5, 'kick_member')]
        errors = find_step_errors(steps)
        self.assertEqual(_codes(errors), [ERROR_INVALID_ARGS])
        self.assertIn('5번째 step', errors[0][1])
        self.assertIn('사라졌습니다', errors[0][1])

    def test_lost_condition_is_remembered_after_more_lookups(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'send_channel_message', summary=True),
                 _step(3, 'get_members'), _step(4, 'send_channel_message', summary=True),
                 _step(5, 'get_members_by_role', role_name='인증'), _step(6, 'kick_member')]
        self.assertEqual(_codes(find_step_errors(steps)), [ERROR_INVALID_ARGS])

    def test_explicit_user_id_is_allowed_after_replaced_list(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'send_channel_message', summary=True),
                 _step(3, 'get_members_by_role', role_name='인증'), _step(4, 'kick_member', user_id='123456789012345678')]
        self.assertEqual(find_step_errors(steps), [])

    def test_missing_order_keeps_written_order(self):
        for tool, args in (('kick_member', {}), ('assign_role', {'role_name': '인증'})):
            with self.subTest(tool=tool):
                payload = {'steps': [
                    _step(1, 'get_members_by_role', role_name='신입'),
                    {'tool': tool, 'args': args},
                ]}
                self.assertTrue(validate_skill(payload).is_valid)
                tools = [s['tool'] for s in payload['steps'] if s['tool'] != 'request_user_approval']
                self.assertEqual(tools, ['get_members_by_role', tool])
                self.assertEqual([s['order'] for s in payload['steps']], list(range(1, len(payload['steps']) + 1)))

    def test_placeholder_user_id_after_all_members_is_rejected(self):
        for tool, args in (('kick_member', {}), ('ban_member', {}), ('remove_role', {'role_name': '신입'})):
            with self.subTest(tool=tool):
                steps = [_step(1, 'get_members', limit=100), _step(2, tool, user_id=' 대상멤버ID ', **args)]
                self.assertEqual(_codes(find_step_errors(steps)), [ERROR_INVALID_ARGS])

    def test_placeholder_user_id_after_lost_condition_is_rejected(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'send_channel_message', summary=True),
                 _step(3, 'get_members_by_role', role_name='인증'), _step(4, 'kick_member', user_id='대상멤버ID')]
        self.assertEqual(_codes(find_step_errors(steps)), [ERROR_INVALID_ARGS])

    def test_placeholder_user_id_after_role_lookup_is_allowed(self):
        steps = [_step(1, 'get_members_by_role', role_name='신입'), _step(2, 'kick_member', user_id='대상멤버ID')]
        self.assertEqual(find_step_errors(steps), [])

    def test_get_members_limit_range(self):
        for limit in (0, -1, 501):
            self.assertEqual(_codes(find_step_errors([_step(1, 'get_members', limit=limit)])), [ERROR_INVALID_ARGS], limit)
        for limit in (1, 100, 500):
            self.assertEqual(find_step_errors([_step(1, 'get_members', limit=limit)]), [], limit)

    def test_prompt_allows_ban_with_join_date(self):
        with open(BACKEND_ROOT / 'ai_engine/prompts/skill_system.txt', encoding='utf-8') as f:
            prompt = f.read()
        self.assertIn('역할이나 가입일 조건이 있으면 정상 요청입니다', prompt)
        self.assertIn('앞 단계의 멤버 목록을 새 목록으로 바꿉니다', prompt)
