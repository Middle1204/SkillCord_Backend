from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from skills.models import Category, Skill

User = get_user_model()


class CommunityApiTests(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(username='u1', password='Password123!')
        self.user2 = User.objects.create_user(username='u2', password='Password123!')
        self.category = Category.objects.create(name='유틸리티', slug='utility')
        self.skill = Skill.objects.create(
            category=self.category,
            name='member_info',
            description='멤버 정보 조회',
            steps=[{'order': 1, 'tool': 'get_members', 'args': {}}],
            required_tools=['get_members'],
        )

    def test_review_updates_avg_rating_and_enforces_single_review_per_author(self):
        self.client.force_authenticate(user=self.user1)
        res1 = self.client.post(
            f'/api/skills/{self.skill.id}/reviews/',
            {'title': '좋아요', 'content': '잘 동작합니다.', 'rating': 5},
            format='json',
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        self.skill.refresh_from_db()
        self.assertEqual(self.skill.avg_rating, Decimal('5.00'))

        # Duplicate review by same user blocked
        dup = self.client.post(
            f'/api/skills/{self.skill.id}/reviews/',
            {'title': '또작성', 'content': '중복', 'rating': 1},
            format='json',
        )
        self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

        # Second user posts 3 -> avg becomes 4.00
        self.client.force_authenticate(user=self.user2)
        res2 = self.client.post(
            f'/api/skills/{self.skill.id}/reviews/',
            {'title': '무난해요', 'content': '보통', 'rating': 3},
            format='json',
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.skill.refresh_from_db()
        self.assertEqual(self.skill.avg_rating, Decimal('4.00'))

        # Comment + non-author delete protection
        comment_res = self.client.post(
            f"/api/reviews/{res1.data['id']}/comments/",
            {'content': '공감합니다!'},
            format='json',
        )
        self.assertEqual(comment_res.status_code, status.HTTP_201_CREATED)

        self.client.force_authenticate(user=self.user1)
        forbidden_del = self.client.delete(f"/api/comments/{comment_res.data['id']}/")
        self.assertEqual(forbidden_del.status_code, status.HTTP_403_FORBIDDEN)

        # Deleting user1's review recalculates avg_rating back to 3.00
        del_review = self.client.delete(f"/api/reviews/{res1.data['id']}/")
        self.assertEqual(del_review.status_code, status.HTTP_204_NO_CONTENT)
        self.skill.refresh_from_db()
        self.assertEqual(self.skill.avg_rating, Decimal('3.00'))
