from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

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
