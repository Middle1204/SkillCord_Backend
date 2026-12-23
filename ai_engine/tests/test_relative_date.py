"""상대 날짜("최근 7일") 인식: 프롬프트에 오늘 날짜와 자주 쓰는 기간 값을 넣는지 확인."""
import sys
import unittest
from datetime import date, datetime, timezone
from unittest import mock

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.skill_generator import build_date_context, generate_skill, korea_today
from ai_engine.tests.test_skill_generator import GOOD, _fake_openai


class DateContextTests(unittest.TestCase):
    def test_contains_today_and_weekday(self):
        self.assertIn('2026-12-22 (화요일, 한국 시간)', build_date_context(date(2026, 12, 22)))

    def test_lists_precomputed_periods(self):
        text = build_date_context(date(2026, 12, 22))
        for line in (
            '- 오늘: after=2026-12-22',
            '- 최근 7일: after=2026-12-15',
            '- 최근 30일: after=2026-11-22',
            '- 이번 주: after=2026-12-21',
            '- 이번 달: after=2026-12-01',
            '- 지난달: after=2026-11-01, before=2026-12-01',
            '- 올해: after=2026-01-01',
        ):
            self.assertIn(line, text)

    def test_last_month_crosses_year(self):
        self.assertIn('- 지난달: after=2025-12-01, before=2026-01-01', build_date_context(date(2026, 1, 5)))


class KoreaTodayTests(unittest.TestCase):
    def test_uses_korean_date_when_utc_is_previous_day(self):
        now = datetime(2026, 12, 21, 23, 30, tzinfo=timezone.utc)  # 한국 12/22 08:30
        self.assertEqual(korea_today(now), date(2026, 12, 22))


class GenerateSkillDateTests(unittest.TestCase):
    def _system_prompt(self, **kwargs):
        module, calls = _fake_openai([GOOD])
        with mock.patch.dict(sys.modules, {'openai': module}):
            generate_skill('최근 7일 가입자 보여줘', ALLOWED_TOOLS, api_key='k', **kwargs)
        return calls[0]['messages'][0]['content']

    def test_given_date_is_sent_to_llm(self):
        self.assertIn('- 최근 7일: after=2026-12-15', self._system_prompt(today=date(2026, 12, 22)))

    def test_defaults_to_current_korean_date(self):
        self.assertIn(korea_today().isoformat(), self._system_prompt())


if __name__ == '__main__':
    unittest.main()
