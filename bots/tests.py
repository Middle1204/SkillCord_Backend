from unittest.mock import AsyncMock, MagicMock, patch

from asgiref.sync import async_to_sync
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from bots.crypto import decrypt_bot_token
from bots.executor import execute_skill_steps, sanitize_command_name
from bots.models import Bot, BotExecutionLog
from skills.models import Category, Skill

User = get_user_model()
TEST_MASTER_KEY = Fernet.generate_key().decode('utf-8')


@override_settings(BOT_TOKEN_MASTER_KEY=TEST_MASTER_KEY)
class BotsSecurityAndApiTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='owner', password='Password123!')
        self.other = User.objects.create_user(username='other', password='Password123!')
        self.category = Category.objects.create(name='모더레이션', slug='moderation')
        self.skill = Skill.objects.create(
            category=self.category,
            name='get_roles',
            description='역할 조회',
            steps=[{'order': 1, 'tool': 'get_roles', 'args': {}}],
            required_tools=['get_roles'],
            is_executable=True,
        )

    def test_bot_token_is_encrypted_and_never_exposed_in_response(self):
        raw_token = 'MTIzNDU2Nzg5MDEyMzQ1Njc4.SECRET.BOT_TOKEN_VALUE'
        self.client.force_authenticate(user=self.owner)

        post_res = self.client.post(
            '/api/bots/me/',
            {'name': 'MyHelper', 'guild_id': '999999', 'bot_token': raw_token},
            format='json',
        )
        self.assertEqual(post_res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(post_res.data['has_token'])
        self.assertNotIn(raw_token, str(post_res.data))
        self.assertNotIn('encrypted_bot_token', post_res.data)

        bot = Bot.objects.get(owner=self.owner)
        self.assertNotEqual(bot.encrypted_bot_token, raw_token)
        self.assertEqual(decrypt_bot_token(bot.encrypted_bot_token), raw_token)

        get_res = self.client.get('/api/bots/me/')
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertNotIn(raw_token, str(get_res.data))
        self.assertNotIn(bot.encrypted_bot_token, str(get_res.data))

    def test_install_toggle_duplicate_and_owner_isolation(self):
        self.client.force_authenticate(user=self.owner)
        self.client.post('/api/bots/me/', {'name': 'MyHelper'}, format='json')

        install_res = self.client.post(
            '/api/bots/me/skills/',
            {'skill_id': self.skill.id},
            format='json',
        )
        self.assertEqual(install_res.status_code, status.HTTP_201_CREATED)
        install_id = install_res.data['id']

        dup_res = self.client.post(
            '/api/bots/me/skills/',
            {'skill_id': self.skill.id},
            format='json',
        )
        self.assertEqual(dup_res.status_code, status.HTTP_409_CONFLICT)

        # Other user cannot toggle or delete owner's installed skill
        self.client.force_authenticate(user=self.other)
        other_patch = self.client.patch(
            f'/api/bots/me/skills/{install_id}/',
            {'is_enabled': False},
            format='json',
        )
        self.assertEqual(other_patch.status_code, status.HTTP_404_NOT_FOUND)

        self.client.force_authenticate(user=self.owner)
        toggle_res = self.client.patch(
            f'/api/bots/me/skills/{install_id}/',
            {'is_enabled': False, 'command_name': 'Role Check!'},
            format='json',
        )
        self.assertEqual(toggle_res.status_code, status.HTTP_200_OK)
        self.assertFalse(toggle_res.data['is_enabled'])
        self.assertEqual(toggle_res.data['effective_command_name'], 'role_check')

    def test_sanitize_command_name_and_executor_with_approval(self):
        self.assertEqual(sanitize_command_name('한글스킬', fallback_id=7), 'skill_7')
        self.assertEqual(sanitize_command_name('Kick Inactive!!'), 'kick_inactive')

        role = MagicMock()
        role.name = '신입'
        member = MagicMock()
        member.display_name = 'NewUser'
        member.roles = [role]
        member.kick = AsyncMock()
        role.members = [member]

        channel = MagicMock()
        channel.id = 555
        channel.name = 'general'
        channel.send = AsyncMock()

        guild = MagicMock()
        guild.roles = [role]
        guild.get_channel.return_value = channel

        steps = [
            {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '대상역할'}},
            {'order': 2, 'tool': 'request_user_approval', 'args': {'action': 'kick_member'}},
            {'order': 3, 'tool': 'kick_member', 'args': {'reason': '테스트'}},
            {'order': 4, 'tool': 'send_channel_message', 'args': {'channel_id': '', 'summary': True}},
        ]

        # 1) 승인 취소 시 강퇴 미실행
        cancelled = async_to_sync(execute_skill_steps)(
            guild=guild,
            channel=channel,
            steps=steps,
            custom_config={'role_name': '신입', 'channel_id': '555'},
            approval_callback=AsyncMock(return_value=False),
        )
        self.assertEqual(cancelled.status, 'cancelled')
        member.kick.assert_not_awaited()

        # 2) 승인 완료 시 강퇴 및 채널 요약 전송
        ok = async_to_sync(execute_skill_steps)(
            guild=guild,
            channel=channel,
            steps=steps,
            custom_config={'role_name': '신입', 'channel_id': '555'},
            approval_callback=AsyncMock(return_value=True),
        )
        self.assertEqual(ok.status, 'success')
        self.assertTrue(ok.requires_approval)
        member.kick.assert_awaited_once_with(reason='테스트')
        channel.send.assert_awaited_once()

    @patch('bots.views.bot_manager.execute_from_web')
    @patch('bots.views.bot_manager.stop_bot')
    @patch('bots.views.bot_manager.start_bot')
    def test_bot_lifecycle_execute_and_logs_api(self, mock_start, mock_stop, mock_exec):
        self.client.force_authenticate(user=self.owner)
        self.client.post('/api/bots/me/', {'name': 'RunBot', 'bot_token': 'tok.123'}, format='json')

        high_skill = Skill.objects.create(
            category=self.category,
            name='kick_member',
            description='강퇴',
            steps=[
                {'order': 1, 'tool': 'request_user_approval', 'args': {'action': 'kick_member'}},
                {'order': 2, 'tool': 'kick_member', 'args': {'user_id': '123456789012345678'}},
            ],
            required_tools=['kick_member', 'request_user_approval'],
            risk_level=Skill.RISK_HIGH,
            is_executable=True,
        )
        inst_res = self.client.post('/api/bots/me/skills/', {'skill_id': high_skill.id}, format='json')
        inst_id = inst_res.data['id']

        start_res = self.client.post('/api/bots/me/start/', {}, format='json')
        self.assertEqual(start_res.status_code, status.HTTP_200_OK)
        mock_start.assert_called_once()

        # high risk requires confirmed=true
        no_confirm = self.client.post(f'/api/bots/me/skills/{inst_id}/execute/', {}, format='json')
        self.assertEqual(no_confirm.status_code, status.HTTP_400_BAD_REQUEST)

        mock_exec.return_value = {'status': 'success', 'summary': '완료'}
        exec_res = self.client.post(
            f'/api/bots/me/skills/{inst_id}/execute/',
            {'confirmed': True},
            format='json',
        )
        self.assertEqual(exec_res.status_code, status.HTTP_200_OK)
        mock_exec.assert_called_once()

        bot = Bot.objects.get(owner=self.owner)
        BotExecutionLog.objects.create(
            bot=bot,
            skill=high_skill,
            skill_name=high_skill.name,
            status=BotExecutionLog.STATUS_SUCCESS,
            summary='로그 확인',
        )
        logs_res = self.client.get('/api/bots/me/logs/')
        self.assertEqual(logs_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(logs_res.data), 1)

        stop_res = self.client.post('/api/bots/me/stop/', {}, format='json')
        self.assertEqual(stop_res.status_code, status.HTTP_200_OK)
        mock_stop.assert_called_once()
