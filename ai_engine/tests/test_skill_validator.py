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
        payload = {'steps': [{'order': 1, 'tool': 'assign_role', 'args': {}}]}
        result = validate_skill(payload)
        self.assertEqual(result.risk_level, 'medium')
        self.assertFalse(result.requires_approval)
        self.assertEqual(len(payload['steps']), 1)


class PromptRuleTests(unittest.TestCase):
    def test_prompt_no_longer_asks_llm_for_approval(self):
        text = PROMPT_PATH.read_text(encoding='utf-8')
        self.assertIn('직접 넣지 마세요', text)


if __name__ == '__main__':
    unittest.main()
