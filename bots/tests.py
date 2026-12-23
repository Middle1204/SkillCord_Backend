from unittest.mock import AsyncMock, MagicMock, patch

from asgiref.sync import async_to_sync
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from bots.crypto import decrypt_bot_token
from bots.executor import execute_skill_steps, infer_slash_params, sanitize_command_name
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

        # 잘못된 형식 토큰(3파트 아님) 거절
        bad_res = self.client.post(
            '/api/bots/me/',
            {'name': 'MyHelper', 'bot_token': 'not-a-valid-token'},
            format='json',
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 앞뒤 공백은 strip() 후 저장
        post_res = self.client.post(
            '/api/bots/me/',
            {'name': 'MyHelper', 'guild_id': '999999', 'bot_token': f'  {raw_token}  '},
            format='json',
        )
        self.assertEqual(post_res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(post_res.data['has_token'])
        self.assertNotIn(raw_token, str(post_res.data))
        self.assertNotIn('encrypted_bot_token', post_res.data)

        bot = Bot.objects.get(owner=self.owner)
        self.assertNotEqual(bot.encrypted_bot_token, raw_token)
        self.assertEqual(decrypt_bot_token(bot.encrypted_bot_token), raw_token)

        # 설정 저장 시 이전 last_error 초기화 확인
        Bot.objects.filter(pk=bot.pk).update(last_error='이전 오류')
        save_res = self.client.post('/api/bots/me/', {'name': 'MyHelper2'}, format='json')
        self.assertEqual(save_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(save_res.data['last_error'], '')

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
        self.assertEqual(sanitize_command_name('한글스킬', fallback_id=7), '한글스킬')
        self.assertEqual(sanitize_command_name('!!!', fallback_id=7), 'skill_7')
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
        self.client.post('/api/bots/me/', {'name': 'RunBot', 'bot_token': 'tok.123.abc'}, format='json')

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

    def test_privileged_intent_timeout_falls_back_to_basic_intents(self):
        from bots.discord_runtime import DiscordBotManager

        bot = Bot.objects.create(
            owner=self.owner,
            name='FallbackBot',
            encrypted_bot_token=self._encrypt('aaa.bbb.ccc'),
        )
        attempts = []

        class FakeClient:
            def __init__(self, bot_id, owner_discord_id, target_guild_id, intents):
                self.privileged = bool(intents.members or intents.message_content)
                attempts.append(self.privileged)
                self.ready_event = MagicMock()
                self.ready_event.is_set.return_value = not self.privileged
                async def _wait():
                    if self.privileged:
                        await __import__('asyncio').sleep(0.05)
                self.ready_event.wait = _wait
                self.user = MagicMock(id=123)
                self.guilds = []
                self.synced_commands = ['skills']
                self.uses_privileged_intents = self.privileged

            def is_ready(self):
                return not self.privileged

            def is_closed(self):
                return False

            async def start(self, token):
                await __import__('asyncio').sleep(5)

            async def close(self):
                pass

        mgr = DiscordBotManager()
        fake_info = {
            'id': bot.id,
            'owner_id': self.owner.id,
            'owner_username': self.owner.username,
            'name': 'FallbackBot',
            'guild_id': '',
            'owner_discord_id': '',
            'token': 'aaa.bbb.ccc',
        }
        with patch('bots.discord_runtime._db_get_bot_start_info', return_value=fake_info), \
             patch('bots.discord_runtime._db_update_bot_state'), \
             patch('bots.discord_runtime.PRIVILEGED_START_TIMEOUT_SEC', 0.05), \
             patch('bots.discord_runtime.SkillCordBot', FakeClient):
            status_data = mgr.start_bot(bot.id)
        self.assertEqual(attempts, [True, False])
        self.assertTrue(status_data['is_running'])
        self.assertFalse(status_data['uses_privileged_intents'])
        mgr.shutdown_all()

    def test_sync_commands_registers_dynamic_skill_slash_commands(self):
        import discord
        from bots.discord_runtime import SkillCordBot
        from bots.models import BotInstalledSkill

        bot = Bot.objects.create(owner=self.owner, name='CmdBot')
        BotInstalledSkill.objects.create(
            bot=bot,
            skill=self.skill,
            command_name='my_role_cmd',
            is_enabled=True,
        )
        client = SkillCordBot(
            bot_id=bot.id,
            owner_discord_id='',
            target_guild_id='',
            intents=discord.Intents.default(),
        )
        client.tree.sync = AsyncMock()
        synced = async_to_sync(client.sync_commands)()
        self.assertIn('my_role_cmd', synced)
        tree_names = [cmd.name for cmd in client.tree.get_commands()]
        self.assertIn('my_role_cmd', tree_names)

    def test_filter_members_by_join_date_kst_inclusive_after(self):
        from datetime import datetime, timedelta, timezone

        kst = timezone(timedelta(hours=9))
        # 2026-12-15 00:00 KST (= 2026-12-14 15:00 UTC) -> after=2026-12-15 포함
        m_exact_kst = MagicMock(display_name='ExactKST', joined_at=datetime(2026, 12, 15, 0, 0, tzinfo=kst))
        # 2026-12-14 23:59 KST -> 제외
        m_before_kst = MagicMock(display_name='BeforeKST', joined_at=datetime(2026, 12, 14, 23, 59, tzinfo=kst))
        # 2026-12-16 00:00 KST -> before=2026-12-16 제외
        m_end_kst = MagicMock(display_name='EndKST', joined_at=datetime(2026, 12, 16, 0, 0, tzinfo=kst))

        guild = MagicMock()
        guild.members = [m_exact_kst, m_before_kst, m_end_kst]
        channel = MagicMock()
        channel.name = '일반'
        channel.send = AsyncMock()

        res = async_to_sync(execute_skill_steps)(
            guild=guild,
            channel=channel,
            steps=[
                {'order': 1, 'tool': 'get_members', 'args': {'limit': 10}},
                {'order': 2, 'tool': 'filter_members_by_join_date', 'args': {'after': '2026-12-15', 'before': '2026-12-16'}},
                {'order': 3, 'tool': 'send_channel_message', 'args': {'summary': True}},
            ],
        )
        self.assertEqual(res.status, 'success')
        sent_text = channel.send.await_args.args[0]
        self.assertIn('ExactKST', sent_text)
        self.assertNotIn('BeforeKST', sent_text)
        self.assertNotIn('EndKST', sent_text)

    def _run_on_empty_role(self, steps, approve=True):
        """아무도 없는 Bye 역할과 12월 가입자 1명이 있는 서버에서 실행한다."""
        from datetime import datetime, timezone

        role = MagicMock(members=[])
        role.name = 'Bye'
        self.bystander = MagicMock(display_name='Bystander', roles=[], joined_at=datetime(2026, 12, 10, tzinfo=timezone.utc))
        for method in ('kick', 'ban', 'add_roles', 'remove_roles'):
            setattr(self.bystander, method, AsyncMock())
        self.approval = AsyncMock(return_value=approve)
        return async_to_sync(execute_skill_steps)(
            guild=MagicMock(roles=[role], members=[self.bystander, MagicMock(joined_at=None, roles=[])]),
            channel=None,
            steps=[{'order': i, 'tool': tool, 'args': args} for i, (tool, args) in enumerate(steps, start=1)],
            approval_callback=self.approval,
        )

    def test_empty_role_with_join_date_does_not_target_other_members(self):
        for tool, args, method in (
            ('kick_member', {}, 'kick'),
            ('ban_member', {}, 'ban'),
            ('remove_role', {'role_name': 'Bye'}, 'remove_roles'),
            ('assign_role', {'role_name': 'Bye'}, 'add_roles'),
        ):
            with self.subTest(tool=tool):
                steps = [
                    ('get_members_by_role', {'role_name': 'Bye'}),
                    ('filter_members_by_join_date', {'after': '2026-12-01'}),
                ]
                if tool != 'assign_role':
                    steps.append(('request_user_approval', {'action': tool}))
                res = self._run_on_empty_role([*steps, (tool, args)])
                self.assertEqual(res.status, 'success')
                getattr(self.bystander, method).assert_not_awaited()
                self.approval.assert_not_awaited()

    def test_no_target_message_and_approval_skipped(self):
        res = self._run_on_empty_role([
            ('get_members_by_role', {'role_name': 'Bye'}),
            ('request_user_approval', {'action': 'kick_member'}),
            ('kick_member', {}),
        ])
        self.assertIn('대상 멤버가 없어 강퇴하지 않았습니다', res.summary)
        self.approval.assert_not_awaited()

    def test_join_date_filter_without_lookup_still_uses_all_members(self):
        res = self._run_on_empty_role([
            ('filter_members_by_join_date', {'after': '2026-12-01'}),
            ('request_user_approval', {'action': 'kick_member'}),
            ('kick_member', {}),
        ], approve=False)
        self.assertEqual(res.status, 'cancelled')
        self.approval.assert_awaited_once()

    def test_explicit_user_id_still_requests_approval(self):
        res = self._run_on_empty_role([
            ('request_user_approval', {'action': 'kick_member'}),
            ('kick_member', {'user_id': '123456789012345678'}),
        ], approve=False)
        self.assertEqual(res.status, 'cancelled')
        self.approval.assert_awaited_once()

    def test_infer_slash_params_for_dynamic_arguments(self):
        # assign_role with placeholder role and fixed user_id -> role only
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'assign_role', 'args': {'role_name': '대상역할', 'user_id': '123456789012345678'}},
            ]),
            ['role'],
        )
        # assign_role with no prior member source and blank user_id -> member + role
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'assign_role', 'args': {'role_name': '대상역할'}},
            ]),
            ['member', 'role'],
        )
        # private text channel with fixed channel_name -> member only
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'create_text_channel', 'args': {'channel_name': '비밀방', 'private': True}},
            ]),
            ['member'],
        )
        # explicit placeholder channel_id -> channel
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'send_channel_message', 'args': {'channel_id': '대상채널ID', 'content': '안녕'}},
            ]),
            ['channel'],
        )
        # fixed role source -> kick_member requires no slash args
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '휴면'}},
                {'order': 2, 'tool': 'kick_member', 'args': {'reason': '정리'}},
            ]),
            [],
        )
        # placeholder role source -> kick_member only asks for role
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '대상역할'}},
                {'order': 2, 'tool': 'kick_member', 'args': {'reason': '정리'}},
            ]),
            ['role'],
        )
        # message input placeholders and bare send_channel_message -> message
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'send_channel_message', 'args': {'content': '입력메시지'}},
            ]),
            ['message'],
        )
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'send_channel_message', 'args': {}},
            ]),
            ['message'],
        )
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'send_channel_message', 'args': {'channel_id': '대상채널ID', 'content': '입력메시지'}},
            ]),
            ['channel', 'message'],
        )
        # read-only summary send does NOT ask for message
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'get_roles', 'args': {}},
                {'order': 2, 'tool': 'send_channel_message', 'args': {'summary': True}},
            ]),
            [],
        )
        # DM + message, nickname, channel_name, purge limit, timeout minutes+reason
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'send_dm', 'args': {'content': '입력메시지'}},
            ]),
            ['member', 'message'],
        )
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'create_text_channel', 'args': {'channel_name': '대상채널명', 'private': True}},
            ]),
            ['member', 'channel_name'],
        )
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'set_nickname', 'args': {'nickname': '입력별명'}},
            ]),
            ['member', 'nickname'],
        )
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'timeout_member', 'args': {'minutes': 0, 'reason': '입력사유'}},
            ]),
            ['member', 'reason', 'minutes'],
        )
        self.assertEqual(
            infer_slash_params([
                {'order': 1, 'tool': 'purge_messages', 'args': {'limit': 0}},
            ]),
            ['limit'],
        )

    def test_sync_commands_binds_dynamic_message_and_channel_slash_args(self):
        import discord
        from bots.discord_runtime import SkillCordBot
        from bots.models import BotInstalledSkill

        msg_skill = Skill.objects.create(
            category=self.category,
            name='메세지전송',
            description='입력한 메시지를 채널에 전송',
            steps=[{'order': 1, 'tool': 'send_channel_message', 'args': {'channel_id': '대상채널ID', 'content': '입력메시지'}}],
            required_tools=['send_channel_message'],
            is_executable=True,
        )
        bot = Bot.objects.create(owner=self.owner, name='MsgCmdBot')
        BotInstalledSkill.objects.create(
            bot=bot,
            skill=msg_skill,
            command_name='메세지전송',
            is_enabled=True,
        )
        client = SkillCordBot(
            bot_id=bot.id,
            owner_discord_id='',
            target_guild_id='',
            intents=discord.Intents.default(),
        )
        client.tree.sync = AsyncMock()
        async_to_sync(client.sync_commands)()

        cmd = client.tree.get_command('메세지전송')
        self.assertIsNotNone(cmd)
        self.assertEqual([(p.name, p.type) for p in cmd.parameters], [
            ('channel', discord.AppCommandOptionType.channel),
            ('message', discord.AppCommandOptionType.string),
        ])

        fake_ch = MagicMock(spec=discord.TextChannel)
        fake_ch.id = 777
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(id=99, display_name='Admin')
        interaction.guild = MagicMock()
        interaction.channel = MagicMock()
        interaction.response = MagicMock(defer=AsyncMock())
        interaction.followup = MagicMock(send=AsyncMock())

        with patch.object(
            client,
            'run_steps_with_channel_approval',
            new=AsyncMock(return_value=MagicMock(status='success', summary='전송 완료')),
        ) as mock_run:
            async_to_sync(cmd.callback)(interaction, channel=fake_ch, message='안녕하세요')
            mock_run.assert_awaited_once()
            cfg = mock_run.await_args.kwargs['custom_config']
            self.assertEqual(cfg['channel_id'], '777')
            self.assertEqual(cfg['content'], '안녕하세요')

    def test_rename_installed_command_and_korean_collision_rules(self):
        from bots.discord_runtime import _db_rename_installed_command
        from bots.models import BotInstalledSkill

        bot = Bot.objects.create(owner=self.owner, name='RenameBot')
        other_skill = Skill.objects.create(
            category=self.category,
            name='other_skill',
            description='다른 스킬',
            steps=[{'order': 1, 'tool': 'get_roles', 'args': {}}],
            required_tools=['get_roles'],
            is_executable=True,
        )
        BotInstalledSkill.objects.create(
            bot=bot,
            skill=self.skill,
            command_name='역할추가',
            is_enabled=True,
        )
        BotInstalledSkill.objects.create(
            bot=bot,
            skill=other_skill,
            command_name='기존명령',
            is_enabled=True,
        )

        # 예약어 거절
        with self.assertRaises(ValueError):
            _db_rename_installed_command(bot.id, '역할추가', 'skills')
        with self.assertRaises(ValueError):
            _db_rename_installed_command(bot.id, '역할추가', 'rename_command')

        # 충돌 거절
        with self.assertRaises(ValueError):
            _db_rename_installed_command(bot.id, '역할추가', '기존명령')

        # 없는 명령어 거절
        with self.assertRaises(ValueError):
            _db_rename_installed_command(bot.id, '없는명령', '새명령')

        # 정상 한글 변경
        changed = _db_rename_installed_command(bot.id, '/역할추가', '/역할패널')
        self.assertEqual(changed['old_name'], '역할추가')
        self.assertEqual(changed['new_name'], '역할패널')
        refreshed = BotInstalledSkill.objects.get(bot=bot, skill=self.skill)
        self.assertEqual(refreshed.command_name, '역할패널')

    def test_sync_commands_binds_typed_korean_role_slash_arg(self):
        import discord
        from bots.discord_runtime import SkillCordBot
        from bots.models import BotInstalledSkill

        role_skill = Skill.objects.create(
            category=self.category,
            name='역할추가',
            description='역할 멤버에게 역할 부여',
            steps=[{'order': 1, 'tool': 'assign_role', 'args': {'role_name': '대상역할', 'user_id': '123456789012345678'}}],
            required_tools=['assign_role'],
            is_executable=True,
        )
        bot = Bot.objects.create(owner=self.owner, name='TypedCmdBot')
        BotInstalledSkill.objects.create(
            bot=bot,
            skill=role_skill,
            command_name='역할추가',
            is_enabled=True,
        )
        client = SkillCordBot(
            bot_id=bot.id,
            owner_discord_id='',
            target_guild_id='',
            intents=discord.Intents.default(),
        )
        client.tree.sync = AsyncMock()
        synced = async_to_sync(client.sync_commands)()
        self.assertIn('역할추가', synced)
        self.assertIn('rename_command', synced)

        cmd = client.tree.get_command('역할추가')
        self.assertIsNotNone(cmd)
        param_names = [p.name for p in cmd.parameters]
        self.assertEqual(param_names, ['role'])
        self.assertEqual(cmd.parameters[0].type, discord.AppCommandOptionType.role)

        # 콜백 실행 시 선택한 Role의 name이 custom_config에 주입되는지 검증
        fake_role = MagicMock(spec=discord.Role)
        fake_role.name = '신입회원'
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(id=99, display_name='Admin')
        interaction.guild = MagicMock()
        interaction.channel = MagicMock()
        interaction.response = MagicMock(defer=AsyncMock())
        interaction.followup = MagicMock(send=AsyncMock())

        with patch.object(
            client,
            'run_steps_with_channel_approval',
            new=AsyncMock(return_value=MagicMock(status='success', summary='완료')),
        ) as mock_run:
            async_to_sync(cmd.callback)(interaction, fake_role)
            mock_run.assert_awaited_once()
            self.assertEqual(mock_run.await_args.kwargs['custom_config']['role_name'], '신입회원')

    def _encrypt(self, raw: str) -> str:
        from bots.crypto import encrypt_bot_token
        return encrypt_bot_token(raw)
