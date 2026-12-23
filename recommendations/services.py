"""추천 및 AI 생성 프롬프트에서 공용으로 사용하는 Skill 후보 조회 헬퍼."""

from django.db.models import Count

from skills.models import Skill


def skill_to_candidate(s: Skill) -> dict:
    """단일 Skill 모델을 추천 엔진 입력 dict로 변환합니다."""
    return {
        'id': s.id,
        'name': s.name,
        'description': s.description,
        'tags': s.tags or [],
        'category_slug': s.category.slug,
        'required_tools': s.required_tools,
        'risk_level': s.risk_level,
        'avg_rating': float(s.avg_rating),
        'review_count': getattr(s, 'review_count', 1 if s.avg_rating else 0),
        'use_count': s.use_count,
    }


def build_recommendation_candidates() -> tuple[dict[int, Skill], list[dict]]:
    """활성 Skill을 review_count와 함께 조회해 추천 엔진 입력 포맷으로 변환합니다."""
    skills_by_id = {
        s.id: s
        for s in Skill.objects.filter(status=Skill.STATUS_ACTIVE, is_public=True)
        .select_related('category')
        .annotate(review_count=Count('reviews'))
    }
    candidates = [skill_to_candidate(s) for s in skills_by_id.values()]
    return skills_by_id, candidates
