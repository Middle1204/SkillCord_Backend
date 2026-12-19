import unittest
from pathlib import Path

from ai_engine.skill_validator import insert_approval_steps, validate_skill

PROMPT_PATH = Path(__file__).resolve().parents[1] / 'prompts' / 'skill_system.txt'


class ApprovalInsertTests(unittest.TestCase):
    def test_inserts_approval_before_high_risk_tool(self):
        payload = {
            'steps': [
                {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '신입'}},
                {'order': 2, 'tool': 'kick_member', 'args': {}},
            ]
        }
        result = validate_skill(payload)
        self.assertTrue(result.is_valid)
        self.assertEqual(
            [s['tool'] for s in payload['steps']],
            ['get_members_by_role', 'request_user_approval', 'kick_member'],
        )
        self.assertEqual([s['order'] for s in payload['steps']], [1, 2, 3])
        self.assertEqual(payload['steps'][1]['args'], {'action': 'kick_member'})
        self.assertIn('request_user_approval', result.required_tools)

    def test_does_not_duplicate_existing_approval(self):
        steps = [
            {'order': 1, 'tool': 'request_user_approval', 'args': {'action': 'ban_member'}},
            {'order': 2, 'tool': 'ban_member', 'args': {}},
        ]
        self.assertEqual(len(insert_approval_steps(steps)), 2)

    def test_each_high_risk_tool_gets_its_own_approval(self):
        steps = [
            {'order': 1, 'tool': 'remove_role', 'args': {}},
            {'order': 2, 'tool': 'kick_member', 'args': {}},
        ]
        tools = [s['tool'] for s in insert_approval_steps(steps)]
        self.assertEqual(
            tools,
            ['request_user_approval', 'remove_role', 'request_user_approval', 'kick_member'],
        )

    def test_sorts_by_order_and_keeps_input_unchanged(self):
        steps = [
            {'order': 2, 'tool': 'kick_member', 'args': {}},
            {'order': 1, 'tool': 'get_members', 'args': {}},
        ]
        out = insert_approval_steps(steps)
        self.assertEqual(out[0]['tool'], 'get_members')
        self.assertEqual(steps[0]['order'], 2)  # 입력은 그대로

    def test_write_only_skill_is_medium_without_approval(self):
        payload = {'steps': [{'order': 1, 'tool': 'assign_role', 'args': {'user_id': '대상멤버ID', 'role_name': '신입'}}]}
        result = validate_skill(payload)
        self.assertEqual(result.risk_level, 'medium')
        self.assertFalse(result.requires_approval)
        self.assertEqual(len(payload['steps']), 1)


class ArgsSchemaTests(unittest.TestCase):
    def _errors(self, steps):
        return validate_skill({'steps': steps}).errors

    def test_valid_args_pass(self):
        self.assertEqual(self._errors([{'order': 1, 'tool': 'get_members', 'args': {'limit': 20}}]), [])

    def test_unknown_arg(self):
        errors = self._errors([{'order': 1, 'tool': 'get_members', 'args': {'zzz': 1}}])
        self.assertTrue(any('zzz' in e for e in errors))

    def test_wrong_type(self):
        self.assertTrue(self._errors([{'order': 1, 'tool': 'get_members', 'args': {'limit': '많이'}}]))
        self.assertTrue(self._errors([{'order': 1, 'tool': 'get_members', 'args': {'limit': True}}]))

    def test_missing_required_arg(self):
        errors = self._errors([{'order': 1, 'tool': 'get_members_by_role', 'args': {}}])
        self.assertTrue(any('role_name' in e for e in errors))

    def test_user_id_can_be_empty_after_previous_step(self):
        steps = [
            {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '신입'}},
            {'order': 2, 'tool': 'assign_role', 'args': {'role_name': '정회원'}},
        ]
        self.assertEqual(self._errors(steps), [])

    def test_user_id_needed_in_first_step(self):
        errors = self._errors([{'order': 1, 'tool': 'assign_role', 'args': {'role_name': '정회원'}}])
        self.assertTrue(any('user_id' in e for e in errors))

    def test_error_codes(self):
        from ai_engine.skill_validator import ERROR_INVALID_ARGS, ERROR_UNKNOWN_TOOL, find_step_errors
        codes = [c for c, _ in find_step_errors([
            {'order': 1, 'tool': 'eval_js', 'args': {}},
            {'order': 2, 'tool': 'get_members', 'args': {'limit': 'x'}},
        ])]
        self.assertEqual(codes, [ERROR_UNKNOWN_TOOL, ERROR_INVALID_ARGS])

    def test_executable_fixtures_still_pass(self):
        import json
        fixture = Path(__file__).resolve().parents[2] / 'skills' / 'fixtures' / 'skills.json'
        rows = [o for o in json.loads(fixture.read_text(encoding='utf-8')) if o['fields'].get('steps')]
        failed = [o['pk'] for o in rows if not validate_skill({'steps': o['fields']['steps']}).is_valid]
        self.assertEqual(failed, [])


class PromptRuleTests(unittest.TestCase):
    def test_prompt_no_longer_asks_llm_for_approval(self):
        text = PROMPT_PATH.read_text(encoding='utf-8')
        self.assertIn('직접 넣지 마세요', text)


if __name__ == '__main__':
    unittest.main()
