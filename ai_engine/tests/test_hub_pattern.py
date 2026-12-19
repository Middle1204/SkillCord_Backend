import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from ai_engine.recommender import (
    PATTERN_MESSAGE,
    detect_repeated_patterns,
    recommend_after_install,
    search_hub,
)
from ai_engine.review_summarizer import summarize_reviews

NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)


def skill(pk, name, description, tags=(), category='moderation', tools=('kick_member',)):
    return {
        'id': pk, 'name': name, 'description': description, 'tags': list(tags),
        'category_slug': category, 'required_tools': list(tools), 'risk_level': 'low',
        'avg_rating': 0.0, 'review_count': 0, 'use_count': 0,
    }


CANDIDATES = [
    skill(1, 'kick_inactive', '오래 활동 안 한 멤버 강퇴', ['강퇴', '미활동']),
    skill(2, 'welcome_message', '새 멤버 환영 메시지 보내기', ['환영', '인사'], 'welcome', ('send_channel_message',)),
    skill(3, 'ban_spammer', '스팸 멤버 차단', ['차단', '스팸']),
    skill(4, 'kick_new_members', '신입 멤버 강퇴', ['강퇴', '신입']),
]


class HubSearchTests(unittest.TestCase):
    def test_finds_by_natural_language(self):
        result = search_hub('환영 인사 메시지', CANDIDATES)
        self.assertEqual(result[0]['skill_id'], 2)

    def test_excludes_installed(self):
        ids = [r['skill_id'] for r in search_hub('멤버 강퇴', CANDIDATES, installed_skill_ids=[1])]
        self.assertNotIn(1, ids)
        self.assertIn(4, ids)

    def test_empty_query(self):
        self.assertEqual(search_hub('  ', CANDIDATES), [])


class AfterInstallTests(unittest.TestCase):
    def test_recommends_similar_not_installed(self):
        result = recommend_after_install(1, CANDIDATES, installed_skill_ids=[1])
        ids = [r['skill_id'] for r in result]
        self.assertIn(4, ids)
        self.assertNotIn(1, ids)
        self.assertTrue(result[0]['reason'].startswith('가져온 Skill과 함께 쓰기 좋아요'))


def log(seq, days_ago=1, saved=None, status='success'):
    return {'tool_sequence': seq, 'created_at': NOW - timedelta(days=days_ago),
            'generated_skill_id': saved, 'status': status}


class RepeatedPatternTests(unittest.TestCase):
    SEQ = ['get_members_by_role', 'kick_member', 'request_user_approval']

    def test_three_times_in_week_is_suggested(self):
        result = detect_repeated_patterns([log(self.SEQ, d) for d in (1, 2, 3)], [], NOW)
        self.assertEqual(result, [{'tool_sequence': self.SEQ, 'count': 3, 'message': PATTERN_MESSAGE}])

    def test_two_times_is_not_enough(self):
        self.assertEqual(detect_repeated_patterns([log(self.SEQ), log(self.SEQ)], [], NOW), [])

    def test_older_than_seven_days_ignored(self):
        logs = [log(self.SEQ, 1), log(self.SEQ, 2), log(self.SEQ, 8)]
        self.assertEqual(detect_repeated_patterns(logs, [], NOW), [])

    def test_saved_or_failed_logs_ignored(self):
        logs = [log(self.SEQ), log(self.SEQ), log(self.SEQ, saved=5), log(self.SEQ, status='failed')]
        self.assertEqual(detect_repeated_patterns(logs, [], NOW), [])

    def test_already_saved_sequence_not_suggested(self):
        logs = [log(self.SEQ, d) for d in (1, 2, 3)]
        self.assertEqual(detect_repeated_patterns(logs, [self.SEQ], NOW), [])

    def test_order_matters_and_iso_strings_work(self):
        logs = [log(self.SEQ), log(self.SEQ), {'tool_sequence': list(reversed(self.SEQ)),
                                               'created_at': (NOW - timedelta(days=1)).isoformat()}]
        self.assertEqual(detect_repeated_patterns(logs, [], NOW), [])


REVIEWS = [
    {'rating': 5, 'title': '강퇴 편해요', 'content': '승인 버튼 있어서 안심, 강퇴 편해요'},
    {'rating': 4, 'title': '좋아요', 'content': '승인 단계가 있어서 실수가 없어요'},
    {'rating': 2, 'title': '느려요', 'content': '멤버가 많으면 느려요'},
]


class ReviewSummaryTests(unittest.TestCase):
    def test_too_few_reviews(self):
        self.assertEqual(summarize_reviews(REVIEWS[:2])['source'], 'none')

    def test_rule_summary_without_key(self):
        result = summarize_reviews(REVIEWS)
        self.assertEqual(result['source'], 'rule')
        self.assertIn('리뷰 3개, 평균 3.7점', result['summary'])
        self.assertIn('승인', result['summary'])

    def test_llm_summary_and_fallback(self):
        def fake(content=None, exc=None):
            class _C:
                def create(self, **kwargs):
                    if exc:
                        raise exc
                    return types.SimpleNamespace(
                        choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))],
                        usage=types.SimpleNamespace(total_tokens=7))

            class OpenAI:
                def __init__(self, **kwargs):
                    self.chat = types.SimpleNamespace(completions=_C())
            return types.SimpleNamespace(OpenAI=OpenAI)

        with mock.patch.dict(sys.modules, {'openai': fake('승인 단계가 좋고 속도가 아쉬워요.')}):
            result = summarize_reviews(REVIEWS, api_key='k')
        self.assertEqual((result['source'], result['token_usage']), ('llm', 7))
        with mock.patch.dict(sys.modules, {'openai': fake(exc=RuntimeError('x'))}):
            res_err = summarize_reviews(REVIEWS, api_key='k')
            self.assertEqual(res_err['source'], 'rule')
            self.assertNotIn('error_code', res_err)

        class FakeAuthError(Exception):
            status_code = 401

        with mock.patch.dict(sys.modules, {'openai': fake(exc=FakeAuthError('expired'))}):
            res_auth = summarize_reviews(REVIEWS, api_key='k')
            self.assertEqual(res_auth['source'], 'rule')
            self.assertEqual(res_auth['error_code'], 'LLM_AUTH_REQUIRED')
            self.assertIn('유효한 API 키', res_auth['warning'])


if __name__ == '__main__':
    unittest.main()
