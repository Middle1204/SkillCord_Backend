"""tool_planner 단위 테스트 (27종 Tool + 경량 LLM / fallback 기준)."""

import json
import unittest
from unittest.mock import MagicMock, patch

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.tool_planner import plan_tools_for_request


def _mock_llm_response(payload: dict | str):
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    msg = MagicMock(content=content)
    choice = MagicMock(message=msg)
    resp = MagicMock(choices=[choice])
    client = MagicMock()
    client.chat.completions.create.return_value = resp
    return client


class ToolPlannerTests(unittest.TestCase):
    def test_finds_tools_and_adds_approval_for_high_risk(self):
        plan = plan_tools_for_request('비활성 역할 멤버를 강퇴하는 스킬 만들어줘', ALLOWED_TOOLS)
        self.assertTrue(plan['can_build'])
        self.assertEqual(plan['planner_source'], 'fallback')
        self.assertEqual(plan['risk_level'], 'high')
        self.assertTrue(plan['requires_approval'])
        names = [t['name'] for t in plan['matched_tools']]
        self.assertIn('kick_member', names)
        self.assertIn('get_members_by_role', names)
        self.assertIn('request_user_approval', names)
        self.assertIn('관리자 승인', plan['role_summary'])

    def test_suggests_channel_message_for_read_only_query(self):
        plan = plan_tools_for_request('역할 목록 조회', ALLOWED_TOOLS)
        self.assertTrue(plan['can_build'])
        self.assertEqual(plan['risk_level'], 'medium')
        names = [t['name'] for t in plan['matched_tools']]
        self.assertIn('get_roles', names)
        self.assertIn('send_channel_message', names)

    def test_private_user_chatroom_is_now_buildable(self):
        plan = plan_tools_for_request('특정 유저용 채팅방이 생성되게 하는 스킬 만들어줘', ALLOWED_TOOLS)
        self.assertTrue(plan['can_build'])
        names = [t['name'] for t in plan['matched_tools']]
        self.assertIn('create_text_channel', names)
        self.assertEqual(plan['missing_capabilities'], [])

    def test_detects_truly_unsupported_capability(self):
        plan = plan_tools_for_request('유튜브 음악 재생하는 스킬 만들어줘', ALLOWED_TOOLS)
        self.assertFalse(plan['can_build'])
        self.assertTrue(any('음악' in m for m in plan['missing_capabilities']))

    def test_unmatched_request_cannot_build(self):
        plan = plan_tools_for_request('오늘 점심 메뉴 추천해줘', ALLOWED_TOOLS)
        self.assertFalse(plan['can_build'])
        self.assertEqual(plan['matched_tools'], [])
        self.assertEqual(plan['missing_capabilities'], [])

    @patch('ai_engine.tool_planner.create_openai_client')
    def test_llm_planner_detects_unsupported_role_clone_request(self, mock_factory):
        mock_factory.return_value = _mock_llm_response({
            'can_build': False,
            'matched_tools': [],
            'missing_capabilities': ['기존 역할의 권한을 읽어 그대로 복제하는 기능'],
            'role_summary': '현재는 새 빈 역할 생성(create_role)만 가능하며 기존 역할의 권한을 복제하는 기능은 지원하지 않습니다.',
        })
        plan = plan_tools_for_request(
            '원하는 역할 복제하는 명령어',
            ALLOWED_TOOLS,
            api_key='test-key',
            base_url='https://example.invalid/v1',
        )
        self.assertEqual(plan['planner_source'], 'llm')
        self.assertFalse(plan['can_build'])
        self.assertEqual(plan['matched_tools'], [])
        self.assertEqual(len(plan['missing_capabilities']), 1)
        self.assertIn('복제', plan['role_summary'])
        mock_factory.assert_called_once_with(api_key='test-key', base_url='https://example.invalid/v1')

    @patch('ai_engine.tool_planner.create_openai_client')
    def test_llm_planner_filters_unknown_tools_and_injects_approval(self, mock_factory):
        mock_factory.return_value = _mock_llm_response({
            'can_build': True,
            'matched_tools': [
                {'name': 'delete_role', 'reason': '지정 역할 삭제'},
                {'name': 'fake_nonexistent_tool', 'reason': '환각 도구'},
                {'name': 'delete_role', 'reason': '중복 도구'},
            ],
            'missing_capabilities': [],
            'role_summary': '지정한 역할을 서버에서 삭제합니다.',
        })
        plan = plan_tools_for_request('역할 삭제 명령어', ALLOWED_TOOLS, api_key='test-key')
        self.assertEqual(plan['planner_source'], 'llm')
        self.assertTrue(plan['can_build'])
        self.assertEqual(plan['risk_level'], 'high')
        self.assertTrue(plan['requires_approval'])
        names = [t['name'] for t in plan['matched_tools']]
        self.assertEqual(names, ['delete_role', 'request_user_approval'])
        self.assertIn('관리자 승인', plan['role_summary'])

    @patch('ai_engine.tool_planner.create_openai_client')
    def test_llm_planner_falls_back_on_error_or_invalid_json(self, mock_factory):
        mock_factory.return_value = _mock_llm_response('not json at all')
        plan_bad_json = plan_tools_for_request('역할 목록 조회', ALLOWED_TOOLS, api_key='test-key')
        self.assertEqual(plan_bad_json['planner_source'], 'fallback')
        self.assertTrue(plan_bad_json['can_build'])

        mock_factory.side_effect = RuntimeError('timeout')
        plan_err = plan_tools_for_request('특정 유저용 채팅방 만들어줘', ALLOWED_TOOLS, api_key='test-key')
        self.assertEqual(plan_err['planner_source'], 'fallback')
        self.assertIn('create_text_channel', [t['name'] for t in plan_err['matched_tools']])
