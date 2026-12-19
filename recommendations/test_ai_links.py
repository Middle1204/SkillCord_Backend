from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from agents.models import AgentGenerationLog
from bots.models import Bot
from community.models import Review
from skills.models import Category, Skill

User = get_user_model()


@override_settings(OPENAI_API_KEY='', GMS_KEY='', OPENAI_BASE_URL='')
class AiLinksApiTests(APITestCase):
    """ai_engine 새 함수와 API 연결 확인 (허브 검색, 장착 후 추천, 공개 검증, 리뷰 요약, 반복 패턴)."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username='u1', password='Password123!')
        mod = Category.objects.create(name='모더레이션', slug='moderation')
        welcome = Category.objects.create(name='환영', slug='welcome')

        def make(name, desc, tags, cat, tools):
            return Skill.objects.create(
                category=cat, name=name, description=desc, tags=tags,
                steps=[{'order': 1, 'tool': tools[0], 'args': {}}], required_tools=tools,
            )

        self.kick_old = make('kick_inactive', '오래 활동 안 한 멤버 강퇴', ['강퇴', '미활동'], mod, ['kick_member'])
        self.kick_new = make('kick_new_members', '신입 멤버 강퇴', ['강퇴', '신입'], mod, ['kick_member'])
        self.welcome = make('welcome_message', '새 멤버 환영 메시지', ['환영', '인사'], welcome, ['get_roles'])

    def tearDown(self):
        cache.clear()

    def test_hub_search(self):
        res = self.client.get('/api/recommendations/hub-search/', {'q': '환영 인사 메시지'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data[0]['skill']['id'], self.welcome.id)
        self.assertEqual(self.client.get('/api/recommendations/hub-search/').data, [])

    def test_install_returns_next_recommendations(self):
        self.client.force_authenticate(self.user)
        Bot.objects.create(owner=self.user, name='bot')
        res = self.client.post('/api/bots/me/skills/', {'skill_id': self.kick_old.id}, format='json')
        self.assertEqual(res.status_code, 201)
        ids = [r['skill']['id'] for r in res.data['recommended_next']]
        self.assertIn(self.kick_new.id, ids)
        self.assertNotIn(self.kick_old.id, ids)

    def test_publish_check(self):
        self.client.force_authenticate(self.user)
        res = self.client.post('/api/skills/publish-check/', {
            'steps': [{'order': 1, 'tool': 'send_channel_message',
                       'args': {'channel_id': '123456789012345678', 'content': 'hi'}}],
            'required_tools': ['send_channel_message'], 'risk_level': 'medium',
        }, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['ok'])
        self.assertEqual(res.data['warnings'][0]['code'], 'HARDCODED_ID')

    def test_review_summary(self):
        for i, rating in enumerate([5, 4, 2]):
            author = User.objects.create_user(username=f'r{i}', password='Password123!')
            Review.objects.create(skill=self.kick_old, author=author, title='승인 좋아요',
                                  content='승인 단계 덕분에 안심', rating=rating)
        res = self.client.get(f'/api/skills/{self.kick_old.id}/review-summary/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['source'], 'rule')
        self.assertIn('리뷰 3개', res.data['summary'])

    def test_generate_suggests_saving_repeated_pattern(self):
        self.client.force_authenticate(self.user)
        # 대체 초안(API 키 없음)의 Tool 순서와 같은 기록 2개 + 이번 생성 1개 = 3번
        seq = ['get_members', 'send_channel_message']
        for _ in range(2):
            AgentGenerationLog.objects.create(user=self.user, prompt='p', status='success', tool_sequence=seq)
        old = AgentGenerationLog.objects.create(user=self.user, prompt='p', status='success', tool_sequence=seq)
        AgentGenerationLog.objects.filter(pk=old.pk).update(created_at=old.created_at - timedelta(days=10))
        res = self.client.post('/api/agents/generate-skill/', {'prompt': '멤버 목록 보여줘'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['pattern_suggestions'][0]['tool_sequence'], seq)
        self.assertEqual(res.data['pattern_suggestions'][0]['count'], 3)
