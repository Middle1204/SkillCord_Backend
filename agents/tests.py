from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from agents.models import AgentGenerationLog
from ai_engine.skill_generator import (
    ERROR_EMPTY_STEPS,
    ERROR_LLM_AUTH,
    ERROR_LLM_CALL,
    SkillGenerationError,
)
from skills.models import Category, Skill

User = get_user_model()


@override_settings(OPENAI_API_KEY='', GMS_KEY='', OPENAI_BASE_URL='')
class AgentsApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username='creator', password='Password123!')
        self.mod = Category.objects.create(name='모더레이션', slug='moderation')
        self.util = Category.objects.create(name='유틸리티', slug='utility')
        Skill.objects.create(
            category=self.mod,
            name='kick_member',
            description='Kick a member from the server\n#강퇴 #멤버',
            tags=['강퇴', '멤버'],
            steps=[{'order': 1, 'tool': 'kick_member', 'args': {}}],
            required_tools=['kick_member'],
            risk_level=Skill.RISK_HIGH,
            is_executable=True,
        )

    def tearDown(self):
        cache.clear()

    def test_requires_authentication(self):
        res = self.client.post(
            '/api/agents/generate-skill/',
            {'prompt': '멤버를 강퇴하는 스킬 만들어줘'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_fallback_generate_and_save_returns_similar_skills_and_logs(self):
        self.client.force_authenticate(user=self.user)
        res = self.client.post(
            '/api/agents/generate-skill/',
            {'prompt': '멤버 강퇴하는 스킬 만들어줘', 'save_to_community': True},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn('similar_skills', res.data)
        self.assertGreaterEqual(len(res.data['similar_skills']), 1)
        self.assertEqual(res.data['draft']['risk_level'], 'high')
        self.assertIsNotNone(res.data['saved_skill'])

        log = AgentGenerationLog.objects.first()
        self.assertIsNotNone(log)
        self.assertEqual(log.status, AgentGenerationLog.STATUS_SUCCESS)
        self.assertIn('kick_member', log.tool_sequence)

    @patch('agents.views.generate_skill')
    def test_skill_generation_error_codes_and_token_logging(self, mock_gen):
        self.client.force_authenticate(user=self.user)

        mock_gen.side_effect = SkillGenerationError(ERROR_EMPTY_STEPS, '단계 없음', token_usage=42)
        res_400 = self.client.post(
            '/api/agents/generate-skill/',
            {'prompt': '아무거나 만들어줘'},
            format='json',
        )
        self.assertEqual(res_400.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_400.data['error_code'], ERROR_EMPTY_STEPS)
        log1 = AgentGenerationLog.objects.first()
        self.assertEqual((log1.error_code, log1.token_usage), (ERROR_EMPTY_STEPS, 42))

        mock_gen.side_effect = SkillGenerationError(ERROR_LLM_CALL, 'Upstream down', token_usage=15)
        res_502 = self.client.post(
            '/api/agents/generate-skill/',
            {'prompt': '다른 스킬 만들어줘'},
            format='json',
        )
        self.assertEqual(res_502.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(res_502.data['error_code'], ERROR_LLM_CALL)

        mock_gen.side_effect = SkillGenerationError(ERROR_LLM_AUTH, '키가 필요합니다.', token_usage=0)
        res_503 = self.client.post(
            '/api/agents/generate-skill/',
            {'prompt': '또 다른 스킬 만들어줘'},
            format='json',
        )
        self.assertEqual(res_503.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(res_503.data['error_code'], ERROR_LLM_AUTH)

    def test_agent_generate_throttle_blocks_sixth_request(self):
        self.client.force_authenticate(user=self.user)
        for idx in range(5):
            ok = self.client.post(
                '/api/agents/generate-skill/',
                {'prompt': f'멤버 목록 조회 스킬 {idx}'},
                format='json',
            )
            self.assertEqual(ok.status_code, status.HTTP_200_OK)

        blocked = self.client.post(
            '/api/agents/generate-skill/',
            {'prompt': '여섯 번째 요청 차단 확인'},
            format='json',
        )
        self.assertEqual(blocked.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_plan_skill_api_returns_tools_and_detects_unsupported(self):
        unauth = self.client.post(
            '/api/agents/plan-skill/',
            {'prompt': '역할 목록 보여줘'},
            format='json',
        )
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.user)
        ok_res = self.client.post(
            '/api/agents/plan-skill/',
            {'prompt': '비활성 역할 멤버 강퇴 스킬 만들어줘'},
            format='json',
        )
        self.assertEqual(ok_res.status_code, status.HTTP_200_OK)
        self.assertTrue(ok_res.data['can_build'])
        self.assertTrue(ok_res.data['requires_approval'])
        tool_names = [t['name'] for t in ok_res.data['matched_tools']]
        self.assertIn('kick_member', tool_names)
        self.assertIn('request_user_approval', tool_names)
        self.assertIn('similar_skills', ok_res.data)

        channel_res = self.client.post(
            '/api/agents/plan-skill/',
            {'prompt': '특정 유저용 채팅방이 생성되게 하는 스킬 만들어줘'},
            format='json',
        )
        self.assertEqual(channel_res.status_code, status.HTTP_200_OK)
        self.assertTrue(channel_res.data['can_build'])
        self.assertIn('create_text_channel', [t['name'] for t in channel_res.data['matched_tools']])

        unsupported_res = self.client.post(
            '/api/agents/plan-skill/',
            {'prompt': '유튜브 음악 재생하는 스킬 만들어줘'},
            format='json',
        )
        self.assertEqual(unsupported_res.status_code, status.HTTP_200_OK)
        self.assertFalse(unsupported_res.data['can_build'])
        self.assertTrue(unsupported_res.data['missing_capabilities'])

    @patch('agents.views.generate_skill')
    def test_generate_skill_uses_approved_tools_with_safety_narrowing(self, mock_gen):
        mock_gen.return_value = {
            'name': 'kick_role_members',
            'description': '역할 멤버 강퇴',
            'category_slug': 'moderation',
            'tags': ['강퇴'],
            'steps': [
                {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '비활성'}},
                {'order': 2, 'tool': 'kick_member', 'args': {}},
            ],
            'token_usage': 10,
        }
        self.client.force_authenticate(user=self.user)
        res = self.client.post(
            '/api/agents/generate-skill/',
            {
                'prompt': '비활성 멤버 강퇴',
                'approved_tools': ['kick_member'],
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        passed_names = {t['name'] for t in mock_gen.call_args.kwargs['allowed_tools']}
        self.assertEqual(
            passed_names,
            {'kick_member', 'get_members_by_role', 'filter_members_by_join_date'},
        )
