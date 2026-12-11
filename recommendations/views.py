from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from ai_engine.recommender import (
    recommend_by_survey,
    recommend_personal,
    recommend_similar,
)
from bots.models import BotInstalledSkill
from skills.models import Skill
from skills.serializers import SkillListSerializer

from .models import UserActivityLog
from .serializers import SurveyRecommendationSerializer


def _serialize_candidates() -> list[dict]:
    skills = Skill.objects.select_related('category').filter(status=Skill.STATUS_ACTIVE)
    return [
        {
            'id': s.id,
            'name': s.name,
            'description': s.description,
            'category_slug': s.category.slug,
            'required_tools': s.required_tools,
            'risk_level': s.risk_level,
            'avg_rating': float(s.avg_rating),
            'use_count': s.use_count,
        }
        for s in skills
    ]


def _hydrate_recommendations(request, recs: list[dict]) -> list[dict]:
    skill_ids = [r['skill_id'] for r in recs]
    skill_map = {
        s.id: s
        for s in Skill.objects.select_related('category', 'author').filter(id__in=skill_ids)
    }
    output = []
    for item in recs:
        skill = skill_map.get(item['skill_id'])
        if skill is None:
            continue
        output.append(
            {
                'skill': SkillListSerializer(skill, context={'request': request}).data,
                'score': item['score'],
                'reason': item['reason'],
            }
        )
    return output


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def personal_recommendations(request):
    """내 봇 장착 Skill과 활동 로그를 바탕으로 개인화 Skill 추천."""
    installed_ids = list(
        BotInstalledSkill.objects.filter(bot__owner=request.user).values_list(
            'skill_id',
            flat=True,
        )
    )
    activity_logs = list(
        UserActivityLog.objects.filter(user=request.user)
        .order_by('-created_at')[:50]
        .values('skill_id', 'action_type')
    )
    recs = recommend_personal(
        preferred_tags=getattr(request.user, 'preferred_tags', []) or [],
        installed_skill_ids=installed_ids,
        activity_logs=activity_logs,
        candidates=_serialize_candidates(),
        top_k=6,
    )
    return Response(_hydrate_recommendations(request, recs))


@api_view(['POST'])
@permission_classes([AllowAny])
def survey_recommendations(request):
    """서버 목적/규모 문답 기반 Skill 추천."""
    serializer = SurveyRecommendationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    recs = recommend_by_survey(
        survey=serializer.validated_data,
        candidates=_serialize_candidates(),
        top_k=6,
    )
    return Response(_hydrate_recommendations(request, recs))


@api_view(['GET'])
@permission_classes([AllowAny])
def similar_skills(request, pk: int):
    """특정 Skill과 콘텐츠 유사도가 높은 Skill 추천."""
    target = get_object_or_404(Skill, pk=pk, status=Skill.STATUS_ACTIVE)
    recs = recommend_similar(
        target_skill_id=target.id,
        candidates=_serialize_candidates(),
        top_k=5,
    )
    return Response(_hydrate_recommendations(request, recs))
