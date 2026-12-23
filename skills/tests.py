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

        # 전체 멤버 대상 고위험 강퇴는 차단되어야 함 (PR #9 안전 규칙)
        unsafe_res = self.client.post(
            '/api/skills/',
            {
                'category_id': self.category.id,
                'name': 'kick_all_unsafe',
                'description': '전체 멤버 강퇴 시도',
                'steps': [
                    {'order': 1, 'tool': 'get_members', 'args': {'limit': 20}},
                    {'order': 2, 'tool': 'kick_member', 'args': {'reason': '장기 미활동'}},
                ],
            },
            format='json',
        )
        self.assertEqual(unsafe_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 역할로 대상을 좁힌 강퇴는 승인 단계 자동 삽입 후 허용
        good_res = self.client.post(
            '/api/skills/',
            {
                'category_id': self.category.id,
                'name': 'kick_inactive',
                'description': '비활성 멤버를 강퇴합니다.',
                'tags': ['강퇴', '정리'],
                'steps': [
                    {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '비활성'}},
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
            ['get_members_by_role', 'request_user_approval', 'kick_member'],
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

    def test_private_skill_hidden_from_public_until_published_after_check(self):
        self.client.force_authenticate(user=self.author)
        priv_res = self.client.post(
            '/api/skills/',
            {
                'category_id': self.category.id,
                'name': 'private_role_lookup',
                'description': '개인 전용 Skill',
                'is_public': False,
                'steps': [{'order': 1, 'tool': 'get_roles', 'args': {}}],
            },
            format='json',
        )
        self.assertEqual(priv_res.status_code, status.HTTP_201_CREATED)
        priv_id = priv_res.data['id']
        self.assertFalse(priv_res.data['is_public'])

        # Stranger cannot see private skill in catalog or detail
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get('/api/skills/').data['count'], 0)
        self.assertEqual(self.client.get(f'/api/skills/{priv_id}/').status_code, status.HTTP_404_NOT_FOUND)

        # Non-author cannot publish
        self.assertEqual(self.client.post(f'/api/skills/{priv_id}/publish/', {}, format='json').status_code, status.HTTP_403_FORBIDDEN)

        # Invalid order cannot be published
        self.client.force_authenticate(user=self.author)
        Skill.objects.filter(pk=priv_id).update(steps=[{'order': 2, 'tool': 'get_roles', 'args': {}}])
        bad_pub = self.client.post(f'/api/skills/{priv_id}/publish/', {}, format='json')
        self.assertEqual(bad_pub.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid order passes publish check and exposes skill publicly
        Skill.objects.filter(pk=priv_id).update(steps=[{'order': 1, 'tool': 'get_roles', 'args': {}}])
        ok_pub = self.client.post(f'/api/skills/{priv_id}/publish/', {}, format='json')
        self.assertEqual(ok_pub.status_code, status.HTTP_200_OK)
        self.assertTrue(ok_pub.data['skill']['is_public'])

        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get('/api/skills/').data['count'], 1)
