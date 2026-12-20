import json
import unittest
from pathlib import Path

from ai_engine.skill_validator import WARNING_HARDCODED_ID, find_hardcoded_ids, validate_skill

FIXTURE = Path(__file__).resolve().parents[2] / 'skills' / 'fixtures' / 'skills.json'
CHANNEL = '123456789012345678'
MEMBER = '987654321098765432'


class HardcodedIdTests(unittest.TestCase):
    def test_id_arg_with_snowflake(self):
        steps = [{'order': 1, 'tool': 'send_channel_message', 'args': {'channel_id': CHANNEL, 'content': 'hi'}}]
        self.assertEqual(
            find_hardcoded_ids(steps),
            [{'order': 1, 'arg': 'channel_id', 'kind': 'channel', 'value': CHANNEL}],
        )

    def test_int_id_is_found(self):
        steps = [{'order': 1, 'tool': 'kick_member', 'args': {'user_id': int(MEMBER)}}]
        self.assertEqual(find_hardcoded_ids(steps)[0]['kind'], 'member')

    def test_mentions_in_text(self):
        text = f'<#{CHANNEL}> 에서 <@!{MEMBER}> 님과 <@&{CHANNEL}> 역할 확인'
        steps = [{'order': 3, 'tool': 'send_channel_message', 'args': {'content': text}}]
        kinds = [(f['order'], f['arg'], f['kind']) for f in find_hardcoded_ids(steps)]
        self.assertEqual(kinds, [(3, 'content', 'channel'), (3, 'content', 'member'), (3, 'content', 'role')])

    def test_placeholders_and_empty_are_not_ids(self):
        steps = [
            {'order': 1, 'tool': 'get_member_by_id', 'args': {'user_id': '대상멤버ID'}},
            {'order': 2, 'tool': 'kick_member', 'args': {}},
            {'order': 3, 'tool': 'get_members', 'args': {'limit': 50}},
            {'order': 4, 'tool': 'send_channel_message', 'args': {'summary': True, 'content': '12345 명'}},
        ]
        self.assertEqual(find_hardcoded_ids(steps), [])

    def test_bad_input_does_not_crash(self):
        self.assertEqual(find_hardcoded_ids(None), [])
        self.assertEqual(find_hardcoded_ids(['x', {'args': 'y'}]), [])

    def test_validation_is_not_blocked(self):
        payload = {'steps': [{'order': 1, 'tool': 'send_channel_message', 'args': {'channel_id': CHANNEL}}]}
        self.assertTrue(validate_skill(payload).is_valid)  # 경고일 뿐 막지 않음
        self.assertEqual(WARNING_HARDCODED_ID, 'HARDCODED_ID')

    def test_collected_fixtures_have_no_hardcoded_ids(self):
        skills = json.loads(FIXTURE.read_text(encoding='utf-8'))
        hits = [o['pk'] for o in skills if find_hardcoded_ids(o['fields'].get('steps') or [])]
        self.assertEqual(hits, [])


if __name__ == '__main__':
    unittest.main()
