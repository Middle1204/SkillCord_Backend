from unittest.mock import patch

from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.discord_oauth import filter_manageable_guilds, sign_oauth_state

User = get_user_model()


class AccountsApiTests(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(
            username='alice',
            password='Password123!',
            nickname='앨리스',
            preferred_tags=['moderation'],
        )
        self.user2 = User.objects.create_user(
            username='bob',
            password='Password123!',
            nickname='밥',
        )

    def test_jwt_login_and_my_profile(self):
        res = self.client.post(
            '/api/auth/login/',
            {'username': 'alice', 'password': 'Password123!'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn('access', res.data)
        self.assertIn('refresh', res.data)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        me_res = self.client.get('/api/auth/me/')
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data['username'], 'alice')
        self.assertNotIn('email', me_res.data)

    def test_follow_toggle_and_self_follow_blocked(self):
        unauth = self.client.post('/api/users/bob/follow/')
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.user1)
        self_res = self.client.post('/api/users/alice/follow/')
        self.assertEqual(self_res.status_code, status.HTTP_400_BAD_REQUEST)

        follow_res = self.client.post('/api/users/bob/follow/')
        self.assertEqual(follow_res.status_code, status.HTTP_200_OK)
        self.assertTrue(follow_res.data['is_following'])
        self.assertEqual(follow_res.data['followers_count'], 1)

        unfollow_res = self.client.post('/api/users/bob/follow/')
        self.assertFalse(unfollow_res.data['is_following'])
        self.assertEqual(unfollow_res.data['followers_count'], 0)


class DiscordOAuthApiTests(APITestCase):
    def test_filter_manageable_guilds_keeps_only_owner_admin_and_manage_guild(self):
        raw = [
            {'id': '1', 'name': 'OwnedServer', 'owner': True, 'permissions': '0'},
            {'id': '2', 'name': 'AdminServer', 'owner': False, 'permissions': str(0x8)},
            {'id': '3', 'name': 'ManagerServer', 'owner': False, 'permissions': str(0x20)},
            {'id': '4', 'name': 'MemberOnlyServer', 'owner': False, 'permissions': str(0x400 | 0x800)},
            {'id': '5', 'name': 'InvalidPerms', 'owner': False, 'permissions': 'abc'},
        ]
        filtered = filter_manageable_guilds(raw)
        self.assertEqual([g['id'] for g in filtered], ['1', '2', '3'])
        self.assertTrue(filtered[0]['owner'])
        self.assertFalse(filtered[1]['owner'])

    @override_settings(DISCORD_CLIENT_ID='', DISCORD_CLIENT_SECRET='')
    def test_discord_login_url_returns_503_when_unconfigured(self):
        res = self.client.get('/api/auth/discord/login/')
        self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    @override_settings(
        DISCORD_CLIENT_ID='123456',
        DISCORD_CLIENT_SECRET='secret-val',
        DISCORD_REDIRECT_URI='http://127.0.0.1:5173/auth/discord/callback',
    )
    def test_discord_login_callback_auto_signup_and_preserves_custom_nickname(self):
        login_res = self.client.get('/api/auth/discord/login/?redirect=/my-bot')
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertIn('scope=identify+guilds', login_res.data['authorize_url'])
        state = login_res.data['state']

        # 위조된 state 거절
        bad_res = self.client.post(
            '/api/auth/discord/callback/',
            {'code': 'abc', 'state': 'tampered-state'},
            format='json',
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        fake_user = {'id': '999888777', 'username': 'cooluser', 'global_name': '쿨유저', 'avatar': 'av1'}
        fake_guilds = [
            {'id': '111', 'name': '내 서버', 'icon': '', 'owner': True},
            {'id': '222', 'name': '관리 서버', 'icon': '', 'owner': False},
        ]

        with patch('accounts.views.exchange_code_for_token', return_value='dc-access'), \
             patch('accounts.views.fetch_discord_user', return_value=fake_user), \
             patch('accounts.views.fetch_discord_guilds', return_value=fake_guilds):
            cb_res = self.client.post(
                '/api/auth/discord/callback/',
                {'code': 'valid-code', 'state': state},
                format='json',
            )

        self.assertEqual(cb_res.status_code, status.HTTP_200_OK)
        self.assertTrue(cb_res.data['is_new_user'])
        self.assertEqual(cb_res.data['redirect'], '/my-bot')
        self.assertEqual(cb_res.data['user']['nickname'], '쿨유저')
        self.assertTrue(cb_res.data['user']['is_discord_linked'])
        self.assertEqual(cb_res.data['user']['discord_id'], '999888777')
        self.assertIn('access', cb_res.data)
        self.assertIn('refresh', cb_res.data)

        # 내 정보 화면에서 닉네임 수정
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {cb_res.data['access']}")
        patch_res = self.client.patch('/api/auth/me/', {'nickname': '커스텀닉'}, format='json')
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['nickname'], '커스텀닉')

        # 관리 가능 서버 목록 조회
        guilds_res = self.client.get('/api/auth/discord/guilds/')
        self.assertEqual(guilds_res.status_code, status.HTTP_200_OK)
        self.assertTrue(guilds_res.data['is_linked'])
        self.assertEqual([g['id'] for g in guilds_res.data['guilds']], ['111', '222'])

        # 재로그인 시 기존 계정 재사용 및 수정된 닉네임 유지
        self.client.credentials()
        new_state = sign_oauth_state('/')
        with patch('accounts.views.exchange_code_for_token', return_value='dc-access-2'), \
             patch('accounts.views.fetch_discord_user', return_value=fake_user), \
             patch('accounts.views.fetch_discord_guilds', return_value=[fake_guilds[0]]):
            cb2_res = self.client.post(
                '/api/auth/discord/callback/',
                {'code': 'valid-code-2', 'state': new_state},
                format='json',
            )

        self.assertEqual(cb2_res.status_code, status.HTTP_200_OK)
        self.assertFalse(cb2_res.data['is_new_user'])
        self.assertEqual(cb2_res.data['user']['id'], cb_res.data['user']['id'])
        self.assertEqual(cb2_res.data['user']['nickname'], '커스텀닉')
        self.assertEqual(SocialAccount.objects.filter(provider='discord', uid='999888777').count(), 1)
        self.assertEqual(len(cb2_res.data['guilds']), 1)

    def test_discord_guilds_returns_unlinked_for_local_user(self):
        local = User.objects.create_user(username='localonly', password='Password123!')
        self.client.force_authenticate(user=local)
        res = self.client.get('/api/auth/discord/guilds/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['is_linked'])
        self.assertEqual(res.data['guilds'], [])
