import unittest

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.recommender import recommend_by_survey, recommend_personal, recommend_similar
from ai_engine.skill_generator import generate_skill
from ai_engine.skill_validator import validate_skill


class AiEngineTests(unittest.TestCase):
    def test_validate_rejects_unknown_tool(self):
        result = validate_skill({'steps': [{'order': 1, 'tool': 'eval_js', 'args': {}}]})
        self.assertFalse(result.is_valid)

    def test_validate_marks_high_risk_tool(self):
        result = validate_skill(
            {
                'steps': [
                    {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': 'test'}},
                    {'order': 2, 'tool': 'kick_member', 'args': {}},
                ]
            }
        )
        self.assertTrue(result.is_valid)
        self.assertEqual(result.risk_level, 'high')
        self.assertTrue(result.requires_approval)

    def test_fallback_generator_produces_valid_skill(self):
        draft = generate_skill('초보자 역할 멤버를 조회해서 강퇴해줘', ALLOWED_TOOLS)
        validation = validate_skill(draft)
        self.assertTrue(validation.is_valid)

    def test_recommenders_exclude_installed_and_rank(self):
        candidates = [
            {
                'id': 1,
                'name': 'Auto Kick',
                'description': 'kick inactive members',
                'category_slug': 'moderation',
                'required_tools': ['kick_member'],
                'risk_level': 'high',
                'avg_rating': 4.8,
                'use_count': 40,
            },
            {
                'id': 2,
                'name': 'Welcome Role',
                'description': 'assign role to new members',
                'category_slug': 'welcome',
                'required_tools': ['assign_role'],
                'risk_level': 'medium',
                'avg_rating': 4.5,
                'use_count': 25,
            },
        ]
        personal = recommend_personal(['welcome'], [1], [], candidates, top_k=5)
        self.assertEqual([item['skill_id'] for item in personal], [2])

        survey = recommend_by_survey({'exclude_high_risk': True}, candidates, top_k=5)
        self.assertEqual([item['skill_id'] for item in survey], [2])

        # 기능이 다른 Skill은 유사도 0.2 미만이라 추천하지 않는다
        similar = recommend_similar(1, candidates, top_k=5)
        self.assertEqual(similar, [])


if __name__ == '__main__':
    unittest.main()
