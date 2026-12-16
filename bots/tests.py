from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from bots.crypto import decrypt_bot_token
from bots.models import Bot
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
            {'is_enabled': False},
            format='json',
        )
        self.assertEqual(toggle_res.status_code, status.HTTP_200_OK)
        self.assertFalse(toggle_res.data['is_enabled'])
