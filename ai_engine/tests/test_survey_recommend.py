"""문답 기반 추천(recommend_by_survey) 기준값 테스트 (fix/ai-survey-recommend).

12/21 문제: 운영 목적 문장과 Skill 설명에서 "특정" 같은 단어 하나만 겹쳐도 점수를 받아
게임 뉴스 공지 요청에 강퇴 Skill이 추천됐다. TF-IDF 유사도 + 기준값 0.25로 바꿨다.
"""

import unittest

from ai_engine.recommender import SURVEY_MIN_SIMILARITY, recommend_by_survey


def _skill(skill_id, name, description, category, risk='low', use_count=0, rating=0.0):
    return {
        'id': skill_id, 'name': name, 'description': description, 'category_slug': category,
        'required_tools': [], 'risk_level': risk, 'avg_rating': rating, 'use_count': use_count,
    }


CANDIDATES = [
    _skill(1, 'moderate_members_by_condition', '특정 역할군을 강퇴하는 명령어\n#강퇴 #역할 #정리', 'moderation', 'high', use_count=1),
    _skill(2, 'news_top', 'Top News from a Country\n#뉴스', 'alert'),
    _skill(3, 'news_topglobal', 'Top Headlines from around the world.\n#뉴스', 'alert'),
    _skill(4, 'welcome', 'Send a welcome message to new members\n#환영 #신입', 'welcome', use_count=5),
    _skill(5, 'kick', 'Kick a user for the given reason.\n#강퇴 #멤버', 'moderation', 'high'),
]
NEWS_PURPOSE = '특정 카테고리(예: 게임)를 가진 채팅방에 해당 카테고리와 관련된 뉴스 또는 이슈가 나오면 공지로 해당 뉴스를 보내주는 기능'


def _ids(recs):
    return [r['skill_id'] for r in recs]


class SurveyRecommendTests(unittest.TestCase):
    def test_threshold_value(self):
        self.assertEqual(SURVEY_MIN_SIMILARITY, 0.25)

    def test_shared_common_word_does_not_recommend_unrelated_skill(self):
        recs = recommend_by_survey({'purpose': NEWS_PURPOSE}, CANDIDATES)
        self.assertNotIn(1, _ids(recs))  # "특정"만 겹치는 강퇴 Skill
        self.assertNotIn(5, _ids(recs))
        self.assertTrue({2, 3} <= set(_ids(recs)))

    def test_reason_shows_similarity(self):
        recs = recommend_by_survey({'purpose': '신입 환영'}, CANDIDATES)
        self.assertEqual(recs[0]['skill_id'], 4)
        self.assertIn('운영 목적과 유사', recs[0]['reason'])

    def test_unrelated_purpose_returns_nothing(self):
        self.assertEqual(recommend_by_survey({'purpose': '주식 가격 알려줘'}, CANDIDATES), [])

    def test_category_only(self):
        recs = recommend_by_survey({'purpose': '', 'preferred_categories': ['welcome']}, CANDIDATES)
        self.assertEqual(_ids(recs), [4])
        self.assertIn('웰컴 · 온보딩', recs[0]['reason'])

    def test_no_condition_falls_back_to_popular(self):
        recs = recommend_by_survey({}, CANDIDATES, top_k=2)
        self.assertEqual(_ids(recs), [4, 1])
        self.assertTrue(all('인기' in r['reason'] for r in recs))

    def test_exclude_high_risk(self):
        recs = recommend_by_survey({'purpose': '오래된 멤버 강퇴', 'exclude_high_risk': True}, CANDIDATES)
        self.assertFalse({1, 5} & set(_ids(recs)))


if __name__ == '__main__':
    unittest.main()
