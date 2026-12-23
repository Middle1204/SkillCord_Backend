from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from bots.models import Bot, BotInstalledSkill
from community.models import Review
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


class PrivateSkillAccessTests(APITestCase):
    """비공개 Skill은 번호를 알아도 작성자만 쓸 수 있다."""

    def setUp(self):
        self.author = User.objects.create_user(username='private_author', password='Password123!')
        self.stranger = User.objects.create_user(username='stranger', password='Password123!')
        category = Category.objects.create(name='모더레이션', slug='moderation')
        self.skill = Skill.objects.create(
            author=self.author,
            category=category,
            name='secret_skill',
            description='비공개',
            steps=[{'order': 1, 'tool': 'get_roles', 'args': {}}],
            required_tools=['get_roles'],
            is_executable=True,
            is_public=False,
        )
        self.review = Review.objects.create(skill=self.skill, author=self.author, rating=5, title='t', content='c')

    def _statuses(self, user):
        self.client.force_authenticate(user=user)
        Bot.objects.get_or_create(owner=user, defaults={'name': f'{user.username}_bot'})
        skill, review = f'/api/skills/{self.skill.id}', f'/api/reviews/{self.review.id}'
        return {
            'install': self.client.post('/api/bots/me/skills/', {'skill_id': self.skill.id}, format='json').status_code,
            'like': self.client.post(f'{skill}/like/').status_code,
            'bookmark': self.client.post(f'{skill}/bookmark/').status_code,
            'similar': self.client.get(f'{skill}/similar/').status_code,
            'reviews': self.client.get(f'{skill}/reviews/').status_code,
            'review': self.client.get(f'{review}/').status_code,
            'review_like': self.client.post(f'{review}/like/').status_code,
            'comments': self.client.get(f'{review}/comments/').status_code,
            'comment': self.client.post(f'{review}/comments/', {'content': 'c'}, format='json').status_code,
        }

    def test_stranger_gets_404_everywhere(self):
        result = self._statuses(self.stranger)
        self.assertEqual(set(result.values()), {404}, result)
        res = self.client.post(
            f'/api/skills/{self.skill.id}/reviews/', {'rating': 1, 'title': 't', 'content': 'c'}, format='json'
        )
        self.assertEqual(res.status_code, 404)
        self.assertFalse(BotInstalledSkill.objects.filter(skill=self.skill).exists())

    def test_author_can_use_own_private_skill(self):
        result = self._statuses(self.author)
        self.assertTrue(all(code in (200, 201) for code in result.values()), result)

    def test_public_skill_stays_open(self):
        Skill.objects.filter(pk=self.skill.pk).update(is_public=True)
        result = self._statuses(self.stranger)
        self.assertTrue(all(code in (200, 201) for code in result.values()), result)

    def test_reviewer_can_delete_own_review_after_skill_becomes_private(self):
        mine = Review.objects.create(skill=self.skill, author=self.stranger, rating=3, title='t', content='c')
        self.client.force_authenticate(user=self.stranger)
        self.assertEqual(self.client.delete(f'/api/reviews/{mine.id}/').status_code, 204)
