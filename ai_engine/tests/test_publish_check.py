import unittest

from ai_engine.skill_validator import check_skill_for_publish

CHANNEL = '123456789012345678'


def codes(items):
    return [i['code'] for i in items]


class PublishCheckTests(unittest.TestCase):
    def test_clean_skill_passes_without_warnings(self):
        skill = {
            'steps': [{'order': 1, 'tool': 'get_members', 'args': {'limit': 10}}],
            'required_tools': ['get_members'],
            'risk_level': 'low',
        }
        result = check_skill_for_publish(skill)
        self.assertTrue(result['ok'])
        self.assertEqual(result['warnings'], [])
        self.assertTrue(result['fixed_skill']['is_executable'])

    def test_empty_steps_blocks(self):
        result = check_skill_for_publish({'steps': []})
        self.assertFalse(result['ok'])
        self.assertEqual(codes(result['errors']), ['EMPTY_STEPS'])
        self.assertIsNone(result['fixed_skill'])

    def test_unknown_tool_and_bad_args_block(self):
        result = check_skill_for_publish({'steps': [
            {'order': 1, 'tool': 'eval_js', 'args': {}},
            {'order': 2, 'tool': 'get_members', 'args': {'limit': 'x'}},
        ]})
        self.assertEqual(codes(result['errors']), ['UNKNOWN_TOOL', 'INVALID_ARGS'])

    def test_order_gap_blocks(self):
        result = check_skill_for_publish({'steps': [
            {'order': 1, 'tool': 'get_members', 'args': {}},
            {'order': 3, 'tool': 'get_roles', 'args': {}},
        ]})
        self.assertEqual(codes(result['errors']), ['INVALID_ORDER'])

    def test_fixes_tools_risk_and_approval(self):
        skill = {
            'steps': [
                {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '신입'}},
                {'order': 2, 'tool': 'kick_member', 'args': {}},
            ],
            'required_tools': ['kick_member'],
            'risk_level': 'low',
        }
        result = check_skill_for_publish(skill)
        self.assertTrue(result['ok'])
        self.assertEqual(codes(result['warnings']), ['REQUIRED_TOOLS_FIXED', 'RISK_ADJUSTED'])
        fixed = result['fixed_skill']
        self.assertEqual([s['tool'] for s in fixed['steps']],
                         ['get_members_by_role', 'request_user_approval', 'kick_member'])
        self.assertEqual(fixed['risk_level'], 'high')
        self.assertTrue(fixed['requires_approval'])
        self.assertEqual(len(skill['steps']), 2)  # 입력은 그대로

    def test_hardcoded_id_warning_lists_items(self):
        skill = {
            'steps': [{'order': 1, 'tool': 'send_channel_message', 'args': {'channel_id': CHANNEL, 'content': 'hi'}}],
            'required_tools': ['send_channel_message'],
            'risk_level': 'medium',
        }
        result = check_skill_for_publish(skill)
        self.assertTrue(result['ok'])
        warning = result['warnings'][0]
        self.assertEqual(warning['code'], 'HARDCODED_ID')
        self.assertEqual(warning['items'][0]['kind'], 'channel')


if __name__ == '__main__':
    unittest.main()
