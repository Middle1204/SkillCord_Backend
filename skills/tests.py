from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from recommendations.models import UserActivityLog
from skills.models import Category, Skill

User = get_user_model()


class SkillsApiTests(APITestCase):
    def setUp(self):
        self.author = User.objects.create_user(username='maker', password='Password123!')
        self.other = User.objects.create_user(username='viewer', password='Password123!')
        self.category = Category.objects.create(name='모더레이션', slug='moderation')

    def test_create_skill_rejects_disallowed_tool_and_inserts_approval_for_high_risk(self):
        self.client.force_authenticate(user=self.author)

        bad_res = self.client.post(
            '/api/skills/',
            {
                'category_id': self.category.id,
                'name': 'bad_eval_skill',
                'description': '위험 코드 실행 시도',
                'steps': [{'order': 1, 'tool': 'eval_js', 'args': {}}],
            },
            format='json',
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        good_res = self.client.post(
            '/api/skills/',
            {
                'category_id': self.category.id,
                'name': 'kick_inactive',
                'description': '비활성 멤버를 강퇴합니다.',
                'tags': ['강퇴', '정리'],
                'steps': [
                    {'order': 1, 'tool': 'get_members', 'args': {'limit': 20}},
                    {'order': 2, 'tool': 'kick_member', 'args': {'reason': '장기 미활동'}},
                ],
            },
            format='json',
        )
        self.assertEqual(good_res.status_code, status.HTTP_201_CREATED)
        skill = Skill.objects.get(pk=good_res.data['id'])
        self.assertEqual(skill.risk_level, Skill.RISK_HIGH)
        self.assertEqual(
            [s['tool'] for s in skill.steps],
            ['get_members', 'request_user_approval', 'kick_member'],
        )
        self.assertEqual(skill.tags, ['강퇴', '정리'])

    def test_non_author_cannot_edit_and_like_logs_activity(self):
        skill = Skill.objects.create(
            author=self.author,
            category=self.category,
            name='role_lookup',
            description='역할 조회 기능',
            tags=['역할조회'],
            steps=[{'order': 1, 'tool': 'get_roles', 'args': {}}],
            required_tools=['get_roles'],
            is_executable=True,
        )

        # Search by tag & author filter
        list_res = self.client.get('/api/skills/?q=역할조회&author=maker')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data['count'], 1)

        # Non-author cannot delete
        self.client.force_authenticate(user=self.other)
        del_res = self.client.delete(f'/api/skills/{skill.id}/')
        self.assertEqual(del_res.status_code, status.HTTP_403_FORBIDDEN)

        # Like logs UserActivityLog
        like_res = self.client.post(f'/api/skills/{skill.id}/like/')
        self.assertEqual(like_res.status_code, status.HTTP_200_OK)
        self.assertTrue(like_res.data['is_liked'])
        self.assertTrue(
            UserActivityLog.objects.filter(
                user=self.other,
                skill=skill,
                action_type=UserActivityLog.ACTION_LIKE,
            ).exists()
        )
