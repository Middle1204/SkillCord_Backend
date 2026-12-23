from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ai_engine.contracts import ALLOWED_TOOLS, HIGH_RISK_TOOLS
from datetime import timedelta

from django.utils import timezone

from ai_engine.recommender import PATTERN_DAYS, detect_repeated_patterns, recommend_by_text
from ai_engine.skill_generator import (
    ERROR_LLM_AUTH,
    ERROR_LLM_CALL,
    SkillGenerationError,
    generate_skill,
)
from ai_engine.skill_validator import check_skill_for_publish, validate_skill
from ai_engine.tool_planner import plan_tools_for_request
from recommendations.services import build_recommendation_candidates
from skills.models import Category, Skill
from skills.serializers import SkillDetailSerializer

from .models import AgentGenerationLog
from .serializers import GenerateSkillRequestSerializer, PlanSkillRequestSerializer
from .throttles import AgentGenerateThrottle

PROMPT_SIMILAR_SKILLS = 5  # 생성 프롬프트에 넣는 수
SHOWN_SIMILAR_SKILLS = 3   # 화면에 보여주는 수


def _pattern_suggestions(user) -> list[dict]:
    """최근 7일 생성 기록에서 같은 Tool 순서를 3번 이상 만들었으면 저장 제안을 돌려줍니다."""
    now = timezone.now()
    logs = list(
        AgentGenerationLog.objects.filter(
            user=user, created_at__gte=now - timedelta(days=PATTERN_DAYS)
        ).values('tool_sequence', 'created_at', 'status', 'generated_skill_id')
    )
    saved = list(
        Skill.objects.filter(author=user).values_list('required_tools', flat=True)
    ) + list(
        Skill.objects.filter(bot_installations__bot__owner=user).values_list('required_tools', flat=True)
    )
    return detect_repeated_patterns(logs, saved, now)


def _find_similar_skills(prompt: str) -> list[dict]:
    """요청 글과 비슷한 활성 Skill을 점수 순으로 찾습니다."""
    skills_by_id, candidates = build_recommendation_candidates()
    return [
        {
            'id': item['skill_id'],
            'name': skills_by_id[item['skill_id']].name,
            'description': skills_by_id[item['skill_id']].description,
            'steps': skills_by_id[item['skill_id']].steps,
            'score': item['score'],
            'reason': item['reason'],
        }
        for item in recommend_by_text(prompt, candidates, top_k=PROMPT_SIMILAR_SKILLS)
    ]


def select_approved_tools(approved_names: list[str] | None) -> list[dict]:
    """사용자 승인 Tool 목록에 맞춰 허용 Tool 부분집합을 구성합니다."""
    if not approved_names:
        return ALLOWED_TOOLS
    chosen = {name for name in approved_names if isinstance(name, str)}
    if chosen & HIGH_RISK_TOOLS:
        chosen |= {'get_members_by_role', 'filter_members_by_join_date'}
    subset = [t for t in ALLOWED_TOOLS if t['name'] in chosen]
    return subset or ALLOWED_TOOLS


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def plan_skill_view(request):
    """LLM 호출 전에 요청에 맞는 Tool을 먼저 탐색하고 수행 역할 계획을 반환합니다."""
    serializer = PlanSkillRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    prompt = serializer.validated_data['prompt']
    plan = plan_tools_for_request(
        prompt,
        ALLOWED_TOOLS,
        api_key=settings.OPENAI_API_KEY or settings.GMS_KEY,
        base_url=settings.OPENAI_BASE_URL or None,
    )
    similar_skills = _find_similar_skills(prompt)
    return Response(
        {
            **plan,
            'similar_skills': similar_skills[:SHOWN_SIMILAR_SKILLS],
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([AgentGenerateThrottle])
def generate_skill_view(request):
    """자연어 요청을 받아 유사 Skill 참고 후 선언형 Skill JSON을 생성·검증합니다."""
    serializer = GenerateSkillRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    prompt = serializer.validated_data['prompt']
    save_to_community = serializer.validated_data['save_to_community']
    selected_tools = select_approved_tools(serializer.validated_data.get('approved_tools'))

    try:
        similar_skills = _find_similar_skills(prompt)
        draft = generate_skill(
            user_prompt=prompt,
            allowed_tools=selected_tools,
            api_key=settings.OPENAI_API_KEY or settings.GMS_KEY,
            base_url=settings.OPENAI_BASE_URL or None,
            similar_skills=similar_skills,
        )
        validation = validate_skill(draft)
        if not validation.is_valid:
            AgentGenerationLog.objects.create(
                user=request.user,
                prompt=prompt,
                status=AgentGenerationLog.STATUS_FAILED,
                token_usage=draft.get('token_usage', 0),
                error_code='VALIDATION_FAILED',
                error_message='; '.join(validation.errors),
            )
            return Response(
                {
                    'detail': '생성된 Skill이 보안 검증을 통과하지 못했습니다.',
                    'error_code': 'VALIDATION_FAILED',
                    'errors': validation.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        skill_name = (draft.get('name') or 'generated_skill')[:100]
        skill_description = draft.get('description') or prompt

        saved_skill = None
        if save_to_community:
            category = (
                Category.objects.filter(slug=draft.get('category_slug')).first()
                or Category.objects.first()
            )
            if category is not None:
                pub = check_skill_for_publish(
                    {
                        'steps': draft['steps'],
                        'required_tools': validation.required_tools,
                        'risk_level': validation.risk_level,
                    }
                )
                target = pub['fixed_skill'] if pub['ok'] and pub['fixed_skill'] else draft
                saved_skill = Skill.objects.create(
                    author=request.user,
                    category=category,
                    name=skill_name,
                    description=skill_description,
                    tags=draft.get('tags', []) if isinstance(draft.get('tags'), list) else [],
                    steps=target['steps'],
                    required_tools=target.get('required_tools', validation.required_tools),
                    risk_level=target.get('risk_level', validation.risk_level),
                    source_type=Skill.SOURCE_AI,
                    is_executable=validation.is_executable,
                    is_public=bool(pub['ok']),
                )

        AgentGenerationLog.objects.create(
            user=request.user,
            generated_skill=saved_skill,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_SUCCESS,
            token_usage=draft.get('token_usage', 0),
            tool_sequence=validation.required_tools,
        )

        payload = {
            'similar_skills': similar_skills[:SHOWN_SIMILAR_SKILLS],
            'draft': {
                **draft,
                'name': skill_name,
                'description': skill_description,
                'required_tools': validation.required_tools,
                'risk_level': validation.risk_level,
                'requires_approval': validation.requires_approval,
                'is_executable': validation.is_executable,
            },
            'pattern_suggestions': [] if saved_skill else _pattern_suggestions(request.user),
            'saved_skill': (
                SkillDetailSerializer(saved_skill, context={'request': request}).data
                if saved_skill
                else None
            ),
        }
        return Response(payload, status=status.HTTP_200_OK)

    except SkillGenerationError as exc:
        AgentGenerationLog.objects.create(
            user=request.user,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_FAILED,
            token_usage=exc.token_usage,
            error_code=exc.code,
            error_message=exc.message,
        )
        if exc.code == ERROR_LLM_AUTH:
            http_status = status.HTTP_503_SERVICE_UNAVAILABLE
        elif exc.code == ERROR_LLM_CALL:
            http_status = status.HTTP_502_BAD_GATEWAY
        else:
            http_status = status.HTTP_400_BAD_REQUEST
        return Response(
            {'detail': exc.message, 'error_code': exc.code},
            status=http_status,
        )

    except Exception as exc:  # pragma: no cover - defensive runtime catch
        AgentGenerationLog.objects.create(
            user=request.user,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_FAILED,
            error_code='UNEXPECTED_ERROR',
            error_message=str(exc),
        )
        return Response(
            {'detail': 'AI Skill 생성 중 오류가 발생했습니다.', 'error_code': 'UNEXPECTED_ERROR'},
            status=status.HTTP_502_BAD_GATEWAY,
        )
