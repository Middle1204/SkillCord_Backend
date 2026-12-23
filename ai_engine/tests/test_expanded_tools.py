"""확장된 27종 ALLOWED_TOOLS 검증 및 executor 동작 테스트."""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from ai_engine.contracts import ALLOWED_TOOL_NAMES, ALLOWED_TOOLS, HIGH_RISK_TOOLS
from ai_engine.skill_validator import ERROR_INVALID_ARGS, find_step_errors, validate_skill


class ExpandedToolsValidatorTests(unittest.TestCase):
    def test_total_tool_count_is_27(self):
        self.assertEqual(len(ALLOWED_TOOLS), 27)
        self.assertEqual(len(ALLOWED_TOOL_NAMES), 27)
        for expected in (
            'get_channels',
            'get_server_info',
            'create_text_channel',
            'create_voice_channel',
            'create_category',
            'rename_channel',
            'delete_channel',
            'create_thread',
            'create_role',
            'delete_role',
            'set_nickname',
            'send_dm',
            'pin_message',
            'purge_messages',
            'timeout_member',
            'unban_member',
        ):
            self.assertIn(expected, ALLOWED_TOOL_NAMES)

    def test_new_high_risk_tools_auto_insert_approval(self):
        for step in (
            {'order': 1, 'tool': 'delete_channel', 'args': {'channel_id': '123456789012345678'}},
            {'order': 1, 'tool': 'delete_role', 'args': {'role_name': '임시'}},
            {'order': 1, 'tool': 'purge_messages', 'args': {'limit': 10}},
            {'order': 1, 'tool': 'timeout_member', 'args': {'user_id': '123456789012345678', 'minutes': 10}},
        ):
            self.assertIn(step['tool'], HIGH_RISK_TOOLS)
            payload = {'steps': [step]}
            result = validate_skill(payload)
            self.assertTrue(result.is_valid, step)
            self.assertTrue(result.requires_approval, step)
            self.assertEqual(payload['steps'][0]['tool'], 'request_user_approval')

    def test_new_arg_range_checks(self):
        self.assertEqual(
            [c for c, _ in find_step_errors([{'order': 1, 'tool': 'purge_messages', 'args': {'limit': 101}}])],
            [ERROR_INVALID_ARGS],
        )
        self.assertEqual(
            [c for c, _ in find_step_errors([{'order': 1, 'tool': 'timeout_member', 'args': {'user_id': '123456789012345678', 'minutes': 50000}}])],
            [ERROR_INVALID_ARGS],
        )
        self.assertEqual(
            [c for c, _ in find_step_errors([{'order': 1, 'tool': 'create_voice_channel', 'args': {'channel_name': '음성', 'user_limit': 100}}])],
            [ERROR_INVALID_ARGS],
        )
        self.assertEqual(
            [c for c, _ in find_step_errors([{'order': 1, 'tool': 'create_role', 'args': {'role_name': '신규', 'color': 'red'}}])],
            [ERROR_INVALID_ARGS],
        )
        self.assertEqual(
            find_step_errors([{'order': 1, 'tool': 'create_role', 'args': {'role_name': '신규', 'color': '#5865F2'}}]),
            [],
        )

    def test_timeout_all_members_is_blocked(self):
        errors = find_step_errors([
            {'order': 1, 'tool': 'get_members', 'args': {}},
            {'order': 2, 'tool': 'timeout_member', 'args': {'minutes': 10}},
        ])
        self.assertEqual([c for c, _ in errors], [ERROR_INVALID_ARGS])

    def test_create_private_text_channel_and_new_executor_tools(self):
        from bots.executor import execute_skill_steps

        target = MagicMock()
        target.id = 123456789012345678
        target.display_name = 'Alice'
        target.send = AsyncMock()
        target.timeout = AsyncMock()

        created_ch = MagicMock()
        created_ch.name = 'vip-alice'

        created_role = MagicMock()
        created_role.name = 'VIP'

        guild = MagicMock()
        guild.name = '테스트서버'
        guild.member_count = 12
        guild.channels = [created_ch]
        guild.roles = [created_role]
        guild.default_role = MagicMock()
        guild.me = MagicMock()
        guild.categories = []
        guild.get_member = MagicMock(return_value=target)
        guild.create_text_channel = AsyncMock(return_value=created_ch)
        guild.create_role = AsyncMock(return_value=created_role)
        guild.unban = AsyncMock()

        channel = MagicMock()
        channel.name = '일반'
        channel.send = AsyncMock()
        channel.purge = AsyncMock(return_value=[1, 2, 3])

        res = asyncio.run(
            execute_skill_steps(
                guild=guild,
                channel=channel,
                steps=[
                    {'order': 1, 'tool': 'get_server_info', 'args': {}},
                    {'order': 2, 'tool': 'get_channels', 'args': {'channel_type': 'all'}},
                    {'order': 3, 'tool': 'create_text_channel', 'args': {'channel_name': 'vip-alice', 'private': True, 'user_id': '123456789012345678'}},
                    {'order': 4, 'tool': 'create_role', 'args': {'role_name': 'VIP', 'color': '#5865F2'}},
                    {'order': 5, 'tool': 'send_dm', 'args': {'user_id': '123456789012345678', 'content': '전용 방 생성!'}},
                    {'order': 6, 'tool': 'purge_messages', 'args': {'limit': 3}},
                    {'order': 7, 'tool': 'timeout_member', 'args': {'user_id': '123456789012345678', 'minutes': 10}},
                    {'order': 8, 'tool': 'unban_member', 'args': {'user_id': '123456789012345678'}},
                ],
            )
        )
        self.assertEqual(res.status, 'success', res.summary)
        overwrites = guild.create_text_channel.await_args.kwargs['overwrites']
        self.assertFalse(overwrites[guild.default_role].view_channel)
        self.assertTrue(overwrites[target].view_channel)
        target.send.assert_awaited_once()
        target.timeout.assert_awaited_once()
        channel.purge.assert_awaited_once_with(limit=3)
        guild.unban.assert_awaited_once()
