"""
하이브리드 Skill 추천 엔진 (팀원 고도화 영역).
1. 인기도 + 문답(Survey) 추천
2. 콘텐츠 유사도 기반 추천 (단어/Tool 자카드 + 코사인 근사, scikit-learn TF-IDF로 고도화 가능)
3. 봇 장착 + 사용자 활동 로그 기반 개인화 추천
"""

import math
import re
from collections import Counter

from .contracts import RecommendationCandidate, RecommendationItem

ACTION_WEIGHTS: dict[str, float] = {
    'view': 1.0,
    'like': 3.0,
    'bookmark': 3.5,
    'install': 5.0,
    'execute': 4.0,
}


def _tokenize(text: str) -> list[str]:
    return re.findall(r'[0-9a-zA-Z가-힣_]+', text.lower())


def _candidate_tokens(c: RecommendationCandidate) -> set[str]:
    tokens = _tokenize(f"{c['name']} {c['description']} {c['category_slug']}")
    tokens.extend(t.lower() for t in c.get('required_tools', []))
    return set(tokens)


def _popularity_score(c: RecommendationCandidate) -> float:
    return float(c.get('avg_rating', 0.0)) * 1.5 + math.log1p(c.get('use_count', 0))


def recommend_by_survey(
    survey: dict,
    candidates: list[RecommendationCandidate],
    top_k: int = 6,
) -> list[RecommendationItem]:
    """문답(서버 목적/선호 카테고리/위험도 제외) 기반 추천."""
    preferred_categories = {s.lower() for s in survey.get('preferred_categories', [])}
    purpose_tokens = set(_tokenize(survey.get('purpose', '')))
    exclude_high_risk = bool(survey.get('exclude_high_risk', False))

    scored: list[RecommendationItem] = []
    for c in candidates:
        if exclude_high_risk and c.get('risk_level') == 'high':
            continue
        score = _popularity_score(c)
        reasons: list[str] = []
        if c['category_slug'].lower() in preferred_categories:
            score += 4.0
            reasons.append(f"선택하신 '{c['category_slug']}' 카테고리 일치")
        overlap = len(purpose_tokens & _candidate_tokens(c))
        if overlap:
            score += overlap * 1.5
            reasons.append('운영 목적 키워드 연관')
        if not reasons:
            reasons.append('커뮤니티 인기 및 평점 상위 Skill')
        scored.append(
            {
                'skill_id': c['id'],
                'score': round(score, 3),
                'reason': ' · '.join(reasons),
            }
        )

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:top_k]


def recommend_similar(
    target_skill_id: int,
    candidates: list[RecommendationCandidate],
    top_k: int = 5,
) -> list[RecommendationItem]:
    """특정 Skill과 기능/설명/카테고리가 유사한 Skill 추천."""
    by_id = {c['id']: c for c in candidates}
    target = by_id.get(target_skill_id)
    if not target:
        return []

    target_tokens = _candidate_tokens(target)
    scored: list[RecommendationItem] = []
    for c in candidates:
        if c['id'] == target_skill_id:
            continue
        c_tokens = _candidate_tokens(c)
        union = target_tokens | c_tokens
        jaccard = (len(target_tokens & c_tokens) / len(union)) if union else 0.0
        same_cat = 0.25 if c['category_slug'] == target['category_slug'] else 0.0
        score = jaccard + same_cat + min(_popularity_score(c) * 0.05, 0.3)
        reason = (
            '같은 카테고리 및 유사 Tool 조합'
            if same_cat and jaccard > 0.1
            else '설명 및 사용 Tool 유사도 기반 추천'
        )
        scored.append({'skill_id': c['id'], 'score': round(score, 3), 'reason': reason})

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:top_k]


def recommend_personal(
    preferred_tags: list[str],
    installed_skill_ids: list[int],
    activity_logs: list[dict],
    candidates: list[RecommendationCandidate],
    top_k: int = 6,
) -> list[RecommendationItem]:
    """내 봇에 장착되지 않은 Skill 중 활동·선호 기반 개인화 추천."""
    installed_set = set(installed_skill_ids)
    by_id = {c['id']: c for c in candidates}

    category_affinity: Counter[str] = Counter()
    for tag in preferred_tags:
        category_affinity[tag.lower()] += 2.0
    for log in activity_logs:
        skill = by_id.get(log.get('skill_id'))
        if skill:
            weight = ACTION_WEIGHTS.get(log.get('action_type', ''), 1.0)
            category_affinity[skill['category_slug'].lower()] += weight

    scored: list[RecommendationItem] = []
    for c in candidates:
        if c['id'] in installed_set:
            continue
        cat_score = category_affinity.get(c['category_slug'].lower(), 0.0)
        pop = _popularity_score(c)
        score = cat_score * 0.6 + pop
        reason = (
            f"최근 관심/활동이 많은 '{c['category_slug']}' 분야 추천"
            if cat_score > 0
            else '내 봇에 아직 없는 인기 검증 Skill'
        )
        scored.append({'skill_id': c['id'], 'score': round(score, 3), 'reason': reason})

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:top_k]


def recommend_by_text(
    request_text: str,
    candidates: list[RecommendationCandidate],
    top_k: int = 3,
    min_score: float = 0.1,
) -> list[RecommendationItem]:
    """자연어 요청 글과 비슷한 Skill 추천 (Skill 생성 전 '이미 비슷한 Skill이 있어요' 제안용).

    점수 = 단어 겹침(요청 단어 중 Skill에 있는 비율) + 인기도 보정(최대 0.3).
    단어 겹침이 min_score보다 낮은 Skill은 뺀다.
    """
    query_tokens = set(_tokenize(request_text))
    if not query_tokens:
        return []

    scored: list[RecommendationItem] = []
    for c in candidates:
        c_tokens = _candidate_tokens(c)
        overlap = len(query_tokens & c_tokens) / len(query_tokens)
        if overlap < min_score:
            continue
        score = overlap + min(_popularity_score(c) * 0.05, 0.3)
        scored.append(
            {'skill_id': c['id'], 'score': round(score, 3), 'reason': '요청 내용과 비슷한 Skill'}
        )

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:top_k]
