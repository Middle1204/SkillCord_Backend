from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from ai_engine.recommender import (
    recommend_after_install,
    recommend_by_survey,
    recommend_personal,
    recommend_similar,
    search_hub,
)
from bots.models import BotExecutionLog, BotInstalledSkill
from skills.access import visible_skills
from skills.models import Skill
from skills.serializers import SkillListSerializer

from .models import UserActivityLog
from .serializers import SurveyRecommendationSerializer
from .services import build_recommendation_candidates, skill_to_candidate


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
    """내 봇 장착 Skill·활동 로그·실행 이력을 바탕으로 개인화 Skill 추천."""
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
    exec_skill_ids = list(
        BotExecutionLog.objects.filter(
            bot__owner=request.user,
            status=BotExecutionLog.STATUS_SUCCESS,
            skill__isnull=False,
        )
        .order_by('-created_at')[:50]
        .values_list('skill_id', flat=True)
    )
    activity_logs.extend(
        {'skill_id': sid, 'action_type': UserActivityLog.ACTION_EXECUTE}
        for sid in exec_skill_ids
    )
    skills_by_id, candidates = build_recommendation_candidates()
    interest_ids = (
        set(installed_ids)
        | {log['skill_id'] for log in activity_logs if log.get('skill_id')}
    )
    missing_ids = interest_ids - set(skills_by_id.keys())
    interest_skills = [
        skill_to_candidate(s)
        for s in Skill.objects.filter(id__in=missing_ids)
        .select_related('category')
        .annotate(review_count=Count('reviews'))
    ] if missing_ids else []
    excluded_skill_ids = list(
        Skill.objects.filter(author=request.user).values_list('id', flat=True)
    )
    recs = recommend_personal(
        preferred_tags=getattr(request.user, 'preferred_tags', []) or [],
        installed_skill_ids=installed_ids,
        activity_logs=activity_logs,
        candidates=candidates,
        top_k=6,
        interest_skills=interest_skills,
        excluded_skill_ids=excluded_skill_ids,
    )
    return Response(_hydrate_recommendations(request, recs))


@api_view(['POST'])
@permission_classes([AllowAny])
def survey_recommendations(request):
    """서버 목적/규모 문답 기반 Skill 추천."""
    serializer = SurveyRecommendationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    _, candidates = build_recommendation_candidates()
    recs = recommend_by_survey(
        survey=serializer.validated_data,
        candidates=candidates,
        top_k=6,
    )
    return Response(_hydrate_recommendations(request, recs))


@api_view(['GET'])
@permission_classes([AllowAny])
def similar_skills(request, pk: int):
    """특정 Skill과 콘텐츠 유사도가 높은 Skill 추천."""
    target = get_object_or_404(visible_skills(request.user), pk=pk)
    installed_ids: list[int] = []
    if request.user.is_authenticated:
        installed_ids = list(
            BotInstalledSkill.objects.filter(bot__owner=request.user).values_list(
                'skill_id',
                flat=True,
            )
        )
    _, candidates = build_recommendation_candidates()
    recs = recommend_similar(
        target_skill_id=target.id,
        candidates=candidates,
        top_k=5,
        installed_skill_ids=installed_ids,
    )
    return Response(_hydrate_recommendations(request, recs))


def _installed_ids(user) -> list[int]:
    if not user.is_authenticated:
        return []
    return list(
        BotInstalledSkill.objects.filter(bot__owner=user).values_list('skill_id', flat=True)
    )


@api_view(['GET'])
@permission_classes([AllowAny])
def hub_search(request):
    """자연어로 공개 Skill 허브 검색. 예: /api/recommendations/hub-search/?q=신입 강퇴"""
    query = (request.query_params.get('q') or '').strip()
    if not query:
        return Response([])
    _, candidates = build_recommendation_candidates()
    recs = search_hub(query, candidates, installed_skill_ids=_installed_ids(request.user))
    return Response(_hydrate_recommendations(request, recs))


def after_install_recommendations(request, skill_id: int) -> list[dict]:
    """장착 직후 "같이 쓰기 좋은 Skill" 3개 (bots.views에서 호출)."""
    _, candidates = build_recommendation_candidates()
    recs = recommend_after_install(
        skill_id, candidates, installed_skill_ids=_installed_ids(request.user), top_k=3
    )
    return _hydrate_recommendations(request, recs)
