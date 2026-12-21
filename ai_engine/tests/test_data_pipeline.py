"""수집 파이프라인 규칙과 skills.json 결과 검사 (Django·네트워크 없이 실행)."""

import json
import tempfile
import unittest
from pathlib import Path

from ai_engine.skill_validator import validate_skill
from data_pipeline.cleaning import EXTRA_TAGS, deduplicate, estimate_risk, keywords_for, to_skill
from data_pipeline.collect_skills import TRANSLATIONS_PATH, to_fixture
from data_pipeline.extractors import extract_python
from data_pipeline.sources import SOURCES

FIXTURE = Path(__file__).resolve().parents[2] / 'skills' / 'fixtures' / 'skills.json'


class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        records = json.loads(FIXTURE.read_text(encoding='utf-8'))
        cls.categories = {r['pk'] for r in records if r['model'] == 'skills.category'}
        cls.skills = [r['fields'] for r in records if r['model'] == 'skills.skill']

    def test_500건_이상이고_이름이_겹치지_않는다(self):
        names = [s['name'] for s in self.skills]
        self.assertGreaterEqual(len(names), 500)
        self.assertEqual(len(names), len(set(names)))

    def test_모든_skill에_등록된_출처가_있다(self):
        prefixes = tuple(f"https://github.com/{s['repo']}/blob/{s['commit']}/" for s in SOURCES)
        for skill in self.skills:
            self.assertTrue(skill['source_url'].startswith(prefixes), skill['name'])
            self.assertLessEqual(len(skill['source_url']), 200)

    def test_모델_제한과_카테고리를_지킨다(self):
        for skill in self.skills:
            self.assertIn(skill['category'], self.categories)
            self.assertLessEqual(len(skill['name']), 100)
            self.assertTrue(skill['description'])

    def test_설명은_한국어이고_태그는_tags_칸에_있다(self):
        for skill in self.skills:
            self.assertRegex(skill['description'], '[가-힣]', skill['name'])
            self.assertNotIn('\n#', skill['description'], skill['name'])
            self.assertIsInstance(skill['tags'], list, skill['name'])
            self.assertTrue(skill['tags'], skill['name'])
            self.assertTrue(all(isinstance(t, str) and t and not t.startswith('#') for t in skill['tags']))

    def test_모든_skill에_번역_원문이_남아_있다(self):
        translations = json.loads(TRANSLATIONS_PATH.read_text(encoding='utf-8'))
        for skill in self.skills:
            entry = translations.get(skill['source_url'])
            self.assertIsNotNone(entry, skill['name'])
            self.assertEqual(entry['name'], skill['name'])
            self.assertEqual(entry['ko'], skill['description'])
            self.assertTrue(entry['en'])

    def test_지어낸_평점과_사용_횟수가_없다(self):
        for skill in self.skills:
            self.assertEqual((skill['avg_rating'], skill['view_count'], skill['use_count']), ('0.00', 0, 0))

    def test_실행_가능한_skill은_검증기를_통과한다(self):
        executable = [s for s in self.skills if s['is_executable']]
        self.assertTrue(executable)
        for skill in executable:
            result = validate_skill({'steps': skill['steps']})
            self.assertTrue(result.is_valid, skill['name'])
            self.assertEqual(result.risk_level, skill['risk_level'])
            self.assertEqual(result.required_tools, skill['required_tools'])
            if result.requires_approval:
                self.assertIn('request_user_approval', skill['required_tools'])


class RuleTests(unittest.TestCase):
    source = {'repo': 'a/b', 'commit': 'c' * 40, 'folders': {'mod/': 'moderation'}}

    def raw(self, **changes):
        return {'name': 'Foo Bar', 'description': 'Kick a member.', 'path': 'mod/x.py', 'line': 3, **changes}

    def test_하위_명령어는_부모_이름까지_붙는다(self):
        code = (
            '@commands.group()\nasync def role(self, ctx):\n    """Role."""\n\n'
            '@role.command(name="add")\nasync def role_add(self, ctx):\n    """Add a role.\n\n    More."""\n'
        )
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'x.py').write_text(code, encoding='utf-8')
            result = list(extract_python(Path(folder)))
        self.assertEqual([(r['name'], r['description']) for r in result], [('role add', 'Add a role.')])

    def test_수집_대상이_아니면_제외한다(self):
        self.assertIsNotNone(to_skill(self.raw(), self.source))
        self.assertIsNone(to_skill(self.raw(path='fun/x.py'), self.source))
        self.assertIsNone(to_skill(self.raw(name='eval'), self.source))
        self.assertIsNone(to_skill(self.raw(description='NOT IMPLEMENTED.'), self.source))

    def test_태그는_tags_칸으로_나간다(self):
        skill = to_skill(self.raw(), self.source)
        self.assertEqual(skill['tags'], ['강퇴', '멤버'])
        self.assertEqual(skill['description'], 'Kick a member.')
        self.assertNotIn('#', skill['description'])

    def test_키워드가_없으면_직접_붙인_태그를_쓴다(self):
        skill = to_skill(self.raw(name='uptime', description='Gives you bot uptime'), self.source)
        self.assertEqual(skill['tags'], EXTRA_TAGS['uptime'])

    def test_fixture는_번역이_있으면_한국어_설명을_쓴다(self):
        skill = to_skill(self.raw(), self.source)
        translations = {skill['source_url']: {'name': skill['name'], 'en': 'Kick a member.', 'ko': '멤버를 강퇴합니다'}}
        record = [r for r in to_fixture([skill], translations) if r['model'] == 'skills.skill'][0]
        self.assertEqual(record['fields']['description'], '멤버를 강퇴합니다')
        self.assertEqual(record['fields']['tags'], ['강퇴', '멤버'])
        record = [r for r in to_fixture([skill], {}) if r['model'] == 'skills.skill'][0]
        self.assertEqual(record['fields']['description'], 'Kick a member.')

    def test_같은_이름은_하나만_남긴다(self):
        skill = to_skill(self.raw(), self.source)
        self.assertEqual(len(deduplicate([skill, dict(skill)])), 1)

    def test_위험도와_키워드(self):
        self.assertEqual(estimate_risk('Ban a member.'), 'high')
        self.assertEqual(estimate_risk('Show all roles.'), 'low')
        self.assertEqual(estimate_risk('Toggle custom ban messages.'), 'medium')
        self.assertEqual(keywords_for('kick', 'Kick a member.'), ['강퇴', '멤버'])
        self.assertNotIn('차단', keywords_for('unban', 'End the active ban for the user.'))


if __name__ == '__main__':
    unittest.main()
