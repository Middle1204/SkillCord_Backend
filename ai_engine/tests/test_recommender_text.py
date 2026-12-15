import unittest

from ai_engine.recommender import recommend_by_text, recommend_similar


def skill(pk, name, description, **changes):
    return {'id': pk, 'name': name, 'description': description, 'category_slug': 'utility',
            'required_tools': [], 'risk_level': 'low', 'avg_rating': 0.0, 'use_count': 0, **changes}


def ids(items):
    return [item['skill_id'] for item in items]


class RecommendByTextTests(unittest.TestCase):
    CANDIDATES = [
        skill(1, '신입 환영 메시지', '새 멤버에게 환영 메시지 전송', avg_rating=4.0, use_count=10),
        skill(2, '비활성 멤버 강퇴', '오래 활동 없는 멤버 강퇴', avg_rating=4.9, use_count=100),
    ]

    def test_finds_matching_skill_first(self):
        self.assertEqual(ids(recommend_by_text('신입 멤버 환영 메시지 보내줘', self.CANDIDATES))[0], 1)

    def test_unrelated_request_returns_nothing(self):
        # 평점·인기가 높아도 유사도 0.2 미만이면 빠진다
        self.assertEqual(recommend_by_text('날씨 알려줘', self.CANDIDATES), [])

    def test_empty_request_or_candidates(self):
        self.assertEqual(recommend_by_text('  ', self.CANDIDATES), [])
        self.assertEqual(recommend_by_text('환영 메시지', []), [])

    def test_korean_particles_still_match(self):
        candidates = [
            skill(1, 'kick', 'Kick a member.\n#강퇴 #멤버'),
            skill(2, 'poll', 'Create a poll.\n#투표 #추가'),
        ]
        self.assertEqual(ids(recommend_by_text('멤버를 강퇴해줘', candidates)), [1])

    def test_tags_field_is_used_when_given(self):
        candidates = [
            skill(1, 'a', 'First.', tags=['투표']),
            skill(2, 'b', 'Second.', tags=['강퇴']),
        ]
        self.assertEqual(ids(recommend_by_text('강퇴', candidates)), [2])

    def test_top_k(self):
        candidates = [skill(i, f'환영 {i}', '환영 메시지 전송') for i in range(1, 8)]
        self.assertEqual(len(recommend_by_text('환영 메시지', candidates)), 3)
        self.assertEqual(len(recommend_by_text('환영 메시지', candidates, top_k=5)), 5)

    def test_reason_tells_when_skill_already_exists(self):
        candidates = [skill(1, '환영 메시지', '환영 메시지', tags=['환영', '메시지'])]
        self.assertEqual(recommend_by_text('환영 메시지', candidates)[0]['reason'], '비슷한 Skill이 이미 있어요')


class ScoreTests(unittest.TestCase):
    def test_score_formula(self):
        # 유사도 1.0, 평점 4.0(리뷰 5개), 사용 횟수 최대 → 0.6 + 0.25×0.8 + 0.15 = 0.95
        candidates = [skill(1, '환영', '환영', tags=['환영'], avg_rating=4.0, review_count=5, use_count=9)]
        self.assertAlmostEqual(recommend_by_text('환영 환영', candidates)[0]['score'], 0.95, places=2)

    def test_single_five_star_review_does_not_win(self):
        candidates = [
            skill(1, '환영', '환영 메시지', avg_rating=5.0, review_count=1),
            skill(2, '환영', '환영 메시지', avg_rating=4.6, review_count=50),
            skill(3, '투표', '투표 만들기', avg_rating=2.0, review_count=50),
        ]
        self.assertEqual(ids(recommend_by_text('환영 메시지', candidates))[0], 2)


class RecommendSimilarTests(unittest.TestCase):
    CANDIDATES = [
        skill(1, 'kick_member', '멤버 강퇴', required_tools=['kick_member']),
        skill(2, 'kick_inactive', '오래된 멤버 강퇴', required_tools=['kick_member']),
        skill(3, 'kick_by_role', '역할로 멤버 강퇴', required_tools=['kick_member']),
        skill(4, 'weather', '오늘 날씨 조회', category_slug='alert'),
    ]

    def test_excludes_itself_and_unrelated(self):
        self.assertEqual(set(ids(recommend_similar(1, self.CANDIDATES))), {2, 3})

    def test_excludes_installed(self):
        self.assertEqual(ids(recommend_similar(1, self.CANDIDATES, installed_skill_ids=[2])), [3])

    def test_unknown_target(self):
        self.assertEqual(recommend_similar(99, self.CANDIDATES), [])


if __name__ == '__main__':
    unittest.main()
