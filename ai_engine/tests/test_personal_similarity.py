"""맞춤 추천이 분야뿐 아니라 내가 쓴 Skill의 내용과 비슷한 것을 먼저 고르는지 확인."""
import unittest

from ai_engine.recommender import recommend_personal


def skill(pk, name, description, tags, tools=(), category='moderation', **extra):
    return {
        'id': pk, 'name': name, 'description': description, 'tags': tags, 'category_slug': category,
        'required_tools': list(tools), 'risk_level': 'low', 'avg_rating': 0.0, 'review_count': 0, 'use_count': 0, **extra,
    }


AUTOMOD = [skill(i, f'automod_{i}', '자동 관리 규칙 묶음을 보여줍니다', ['조회', '설정']) for i in range(1, 8)]
KICK = skill(60, 'kick', '사유와 함께 사용자를 강퇴합니다', ['강퇴', '멤버'], ['kick_member'])
PRUNE = skill(61, 'prune_kick', '활동이 없는 사용자를 강퇴합니다', ['강퇴', '멤버'], ['kick_member'])
WELCOME = skill(62, 'greet', '새 멤버에게 환영 메시지를 보냅니다', ['환영'], category='welcome')
MY_KICK = skill(90, 'kick_by_role', '특정 역할을 가진 멤버를 강퇴합니다', ['강퇴', '역할'], ['kick_member'])
POOL = [*AUTOMOD, KICK, PRUNE, WELCOME, MY_KICK]


def ids(items):
    return [item['skill_id'] for item in items]


class PersonalSimilarityTests(unittest.TestCase):
    def test_installed_skill_brings_similar_skills_first(self):
        recs = recommend_personal([], [90], [], POOL, top_k=3)
        self.assertEqual(set(ids(recs)[:2]), {60, 61})
        self.assertIn('kick_by_role', recs[0]['reason'])
        self.assertIn('비슷한', recs[0]['reason'])

    def test_executed_skill_counts_as_interest(self):
        recs = recommend_personal([], [], [{'skill_id': 90, 'action_type': 'execute'}], POOL, top_k=3)
        self.assertEqual(set(ids(recs)[:2]), {60, 61})

    def test_used_skill_is_not_recommended_because_of_itself(self):
        recs = recommend_personal([], [], [{'skill_id': 60, 'action_type': 'view'}], POOL, top_k=1)
        self.assertNotEqual(ids(recs), [60])

    def test_private_skill_outside_candidates_can_be_the_interest(self):
        public = [c for c in POOL if c['id'] != 90]
        recs = recommend_personal([], [90], [], public, top_k=2, interest_skills=[MY_KICK])
        self.assertEqual(set(ids(recs)), {60, 61})

    def test_excluded_skills_are_left_out(self):
        recs = recommend_personal([], [90], [], POOL, top_k=len(POOL), excluded_skill_ids=[60])
        self.assertNotIn(60, ids(recs))
        self.assertNotIn(90, ids(recs))

    def test_preferred_category_is_used_without_activity(self):
        recs = recommend_personal(['welcome'], [], [], POOL, top_k=1)
        self.assertEqual(ids(recs), [62])
        self.assertIn('웰컴', recs[0]['reason'])

    def test_popular_skill_first_without_any_interest(self):
        popular = {**WELCOME, 'id': 99, 'use_count': 10}
        recs = recommend_personal([], [], [], [*POOL, popular], top_k=1)
        self.assertEqual(ids(recs), [99])


if __name__ == '__main__':
    unittest.main()
