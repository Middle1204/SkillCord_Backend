import unittest

from ai_engine.recommender import recommend_by_text


class RecommendByTextTests(unittest.TestCase):
    CANDIDATES = [
        {'id': 1, 'name': '신입 환영 메시지', 'description': '새 멤버에게 환영 메시지 전송',
         'category_slug': 'welcome', 'required_tools': ['send_channel_message'],
         'risk_level': 'medium', 'avg_rating': 4.0, 'use_count': 10},
        {'id': 2, 'name': '비활성 멤버 강퇴', 'description': '오래 활동 없는 멤버 강퇴',
         'category_slug': 'moderation', 'required_tools': ['kick_member'],
         'risk_level': 'high', 'avg_rating': 4.9, 'use_count': 100},
    ]

    def test_finds_matching_skill_first(self):
        items = recommend_by_text('신입 멤버 환영 메시지 보내줘', self.CANDIDATES)
        self.assertEqual(items[0]['skill_id'], 1)

    def test_unrelated_request_returns_nothing(self):
        self.assertEqual(recommend_by_text('날씨 알려줘', self.CANDIDATES), [])

    def test_empty_request(self):
        self.assertEqual(recommend_by_text('', self.CANDIDATES), [])


if __name__ == '__main__':
    unittest.main()
