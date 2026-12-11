from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.skill_generator import generate_skill
from ai_engine.skill_validator import validate_skill
from skills.models import Category, Skill
from skills.serializers import SkillDetailSerializer

from .models import AgentGenerationLog
from .serializers import GenerateSkillRequestSerializer
from .throttles import AgentGenerateThrottle


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([AgentGenerateThrottle])
def generate_skill_view(request):
    """자연어 요청을 받아 선언형 Skill JSON 초안을 생성·검증하고 로그를 기록합니다."""
    serializer = GenerateSkillRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    prompt = serializer.validated_data['prompt']
    save_to_community = serializer.validated_data['save_to_community']

    try:
        draft = generate_skill(
            user_prompt=prompt,
            allowed_tools=ALLOWED_TOOLS,
            api_key=settings.OPENAI_API_KEY or settings.GMS_KEY,
            base_url=settings.OPENAI_BASE_URL or None,
        )
        validation = validate_skill(draft)
        if not validation.is_valid:
            AgentGenerationLog.objects.create(
                user=request.user,
                prompt=prompt,
                status=AgentGenerationLog.STATUS_FAILED,
                error_message='; '.join(validation.errors),
            )
            return Response(
                {'detail': '생성된 Skill이 보안 검증을 통과하지 못했습니다.', 'errors': validation.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        saved_skill = None
        if save_to_community:
            category = (
                Category.objects.filter(slug=draft.get('category_slug')).first()
                or Category.objects.first()
            )
            if category is not None:
                saved_skill = Skill.objects.create(
                    author=request.user,
                    category=category,
                    name=draft['name'],
                    description=draft['description'],
                    steps=draft['steps'],
                    required_tools=validation.required_tools,
                    risk_level=validation.risk_level,
                    source_type=Skill.SOURCE_AI,
                    is_executable=validation.is_executable,
                )

        AgentGenerationLog.objects.create(
            user=request.user,
            generated_skill=saved_skill,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_SUCCESS,
            token_usage=draft.get('token_usage', 0),
        )

        payload = {
            'draft': {
                **draft,
                'required_tools': validation.required_tools,
                'risk_level': validation.risk_level,
                'requires_approval': validation.requires_approval,
                'is_executable': validation.is_executable,
            },
            'saved_skill': (
                SkillDetailSerializer(saved_skill, context={'request': request}).data
                if saved_skill
                else None
            ),
        }
        return Response(payload, status=status.HTTP_200_OK)

    except Exception as exc:  # pragma: no cover - defensive runtime catch
        AgentGenerationLog.objects.create(
            user=request.user,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_FAILED,
            error_message=str(exc),
        )
        return Response(
            {'detail': 'AI Skill 생성 중 오류가 발생했습니다.'},
            status=status.HTTP_502_BAD_GATEWAY,
        )
