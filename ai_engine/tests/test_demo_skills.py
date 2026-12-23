"""시연용 Skill fixture(demo_skills.json)가 저장·공개·실행할 수 있는 형태인지 확인."""
import json
import unittest
from pathlib import Path

from ai_engine.skill_validator import check_skill_for_publish

FIXTURES = Path(__file__).resolve().parents[2] / 'skills' / 'fixtures'


def _load(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


class DemoSkillFixtureTests(unittest.TestCase):
    def setUp(self):
        self.demo = _load('demo_skills.json')

    def _tools(self, name):
        skill = next(r['fields'] for r in self.demo if r['fields']['name'] == name)
        return [s['tool'] for s in skill['steps']]

    def test_recent_joiners_filters_then_reports(self):
        self.assertEqual(self._tools('demo_recent_joiners'), ['filter_members_by_join_date', 'send_channel_message'])

    def test_role_recent_joiners_narrows_role_by_join_date(self):
        self.assertEqual(
            self._tools('demo_role_recent_joiners'),
            ['get_members_by_role', 'filter_members_by_join_date', 'send_channel_message'],
        )

    def test_stored_values_match_publish_check(self):
        for record in self.demo:
            fields = record['fields']
            result = check_skill_for_publish(fields)
            self.assertTrue(result['ok'], result['errors'])
            self.assertNotIn('REQUIRED_TOOLS_FIXED', [w['code'] for w in result['warnings']])
            self.assertNotIn('RISK_ADJUSTED', [w['code'] for w in result['warnings']])

    def test_does_not_overwrite_collected_skills(self):
        collected = {r['pk'] for r in _load('skills.json') if r['model'] == 'skills.skill'}
        self.assertFalse(collected & {r['pk'] for r in self.demo})


if __name__ == '__main__':
    unittest.main()
