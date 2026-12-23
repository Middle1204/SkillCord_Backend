"""tool_planner 단위 테스트 (27종 Tool 기준)."""

import unittest

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.tool_planner import plan_tools_for_request


class ToolPlannerTests(unittest.TestCase):
    def test_finds_tools_and_adds_approval_for_high_risk(self):
        plan = plan_tools_for_request('비활성 역할 멤버를 강퇴하는 스킬 만들어줘', ALLOWED_TOOLS)
        self.assertTrue(plan['can_build'])
        self.assertEqual(plan['risk_level'], 'high')
        self.assertTrue(plan['requires_approval'])
        names = [t['name'] for t in plan['matched_tools']]
        self.assertIn('kick_member', names)
        self.assertIn('get_members_by_role', names)
        self.assertIn('request_user_approval', names)
        self.assertIn('관리자 승인', plan['role_summary'])

    def test_suggests_channel_message_for_read_only_query(self):
        plan = plan_tools_for_request('역할 목록 조회', ALLOWED_TOOLS)
        self.assertTrue(plan['can_build'])
        self.assertEqual(plan['risk_level'], 'medium')
        names = [t['name'] for t in plan['matched_tools']]
        self.assertIn('get_roles', names)
        self.assertIn('send_channel_message', names)

    def test_private_user_chatroom_is_now_buildable(self):
        plan = plan_tools_for_request('특정 유저용 채팅방이 생성되게 하는 스킬 만들어줘', ALLOWED_TOOLS)
        self.assertTrue(plan['can_build'])
        names = [t['name'] for t in plan['matched_tools']]
        self.assertIn('create_text_channel', names)
        self.assertEqual(plan['missing_capabilities'], [])

    def test_detects_truly_unsupported_capability(self):
        plan = plan_tools_for_request('유튜브 음악 재생하는 스킬 만들어줘', ALLOWED_TOOLS)
        self.assertFalse(plan['can_build'])
        self.assertTrue(any('음악' in m for m in plan['missing_capabilities']))

    def test_unmatched_request_cannot_build(self):
        plan = plan_tools_for_request('오늘 점심 메뉴 추천해줘', ALLOWED_TOOLS)
        self.assertFalse(plan['can_build'])
        self.assertEqual(plan['matched_tools'], [])
        self.assertEqual(plan['missing_capabilities'], [])
