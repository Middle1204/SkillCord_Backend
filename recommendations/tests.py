from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from bots.models import Bot, BotInstalledSkill
from recommendations.models import UserActivityLog
from skills.models import Category, Skill

User = get_user_model()


class RecommendationsApiTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='rec_user',
            password='Password123!',
            preferred_tags=['welcome'],
        )
        self.mod = Category.objects.create(name='모더레이션', slug='moderation')
        self.welcome = Category.objects.create(name='웰컴', slug='welcome')

        self.kick = Skill.objects.create(
            category=self.mod,
            name='kick_member',
            description='Kick inactive members\n#강퇴 #멤버',
            tags=['강퇴', '멤버'],
            steps=[{'order': 1, 'tool': 'kick_member', 'args': {}}],
            required_tools=['kick_member'],
            risk_level=Skill.RISK_HIGH,
            use_count=50,
        )
        self.warn = Skill.objects.create(
            category=self.mod,
            name='warn_member',
            description='Warn disruptive members\n#경고 #멤버',
            tags=['경고', '멤버'],
            steps=[{'order': 1, 'tool': 'send_channel_message', 'args': {}}],
            required_tools=['send_channel_message'],
            risk_level=Skill.RISK_MEDIUM,
            use_count=20,
        )
        self.greet = Skill.objects.create(
            category=self.welcome,
            name='welcome_greeting',
            description='Send welcome message to new members\n#환영 #멤버',
            tags=['환영', '멤버'],
            steps=[{'order': 1, 'tool': 'send_channel_message', 'args': {}}],
            required_tools=['send_channel_message'],
            risk_level=Skill.RISK_MEDIUM,
            use_count=10,
        )

    def test_survey_excludes_high_risk(self):
        res = self.client.post(
            '/api/recommendations/survey/',
            {
                'purpose': '신규 멤버 환영',
                'server_size': 'small',
                'preferred_categories': ['welcome'],
                'exclude_high_risk': True,
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [item['skill']['id'] for item in res.data]
        self.assertNotIn(self.kick.id, ids)
        self.assertEqual(ids[0], self.greet.id)

        blank_res = self.client.post(
            '/api/recommendations/survey/',
            {'purpose': '', 'server_size': 'small', 'preferred_categories': [], 'exclude_high_risk': False},
            format='json',
        )
        self.assertEqual(blank_res.status_code, status.HTTP_200_OK)

    def test_personal_and_similar_exclude_bot_installed_skills(self):
        bot = Bot.objects.create(owner=self.user, name='RecBot')
        BotInstalledSkill.objects.create(bot=bot, skill=self.warn)
        UserActivityLog.objects.create(
            user=self.user,
            skill=self.greet,
            action_type=UserActivityLog.ACTION_LIKE,
        )

        self.client.force_authenticate(user=self.user)
        personal = self.client.get('/api/recommendations/personal/')
        self.assertEqual(personal.status_code, status.HTTP_200_OK)
        personal_ids = [item['skill']['id'] for item in personal.data]
        self.assertNotIn(self.warn.id, personal_ids)

        similar = self.client.get(f'/api/skills/{self.kick.id}/similar/')
        self.assertEqual(similar.status_code, status.HTTP_200_OK)
        similar_ids = [item['skill']['id'] for item in similar.data]
        self.assertNotIn(self.warn.id, similar_ids)

    def test_personal_uses_private_interest_and_execution_logs_and_excludes_authored(self):
        from bots.models import BotExecutionLog

        private_kick = Skill.objects.create(
            author=self.user,
            category=self.mod,
            name='my_private_kick',
            description='비활성 멤버 강퇴',
            tags=['강퇴', '비활성'],
            steps=[{'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '신입'}}],
            required_tools=['get_members_by_role'],
            risk_level=Skill.RISK_LOW,
            is_public=False,
        )
        authored_public = Skill.objects.create(
            author=self.user,
            category=self.mod,
            name='my_public_kick_tool',
            description='내가 만든 공개 강퇴 도구',
            tags=['강퇴'],
            steps=[{'order': 1, 'tool': 'get_roles', 'args': {}}],
            required_tools=['get_roles'],
            risk_level=Skill.RISK_LOW,
            is_public=True,
        )
        bot = Bot.objects.create(owner=self.user, name='ExecBot')
        BotExecutionLog.objects.create(
            bot=bot,
            skill=private_kick,
            skill_name=private_kick.name,
            status=BotExecutionLog.STATUS_SUCCESS,
        )

        self.client.force_authenticate(user=self.user)
        res = self.client.get('/api/recommendations/personal/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [item['skill']['id'] for item in res.data]
        self.assertNotIn(authored_public.id, ids)
        self.assertNotIn(private_kick.id, ids)
        self.assertEqual(ids[0], self.kick.id)
        self.assertIn('my_private_kick', res.data[0]['reason'])
