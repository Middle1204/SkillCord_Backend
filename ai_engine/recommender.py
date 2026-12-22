"""
하이브리드 Skill 추천 엔진 (팀원 고도화 영역).
1. 인기도 + 문답(Survey) 추천
2. 콘텐츠 유사도 기반 추천 (글자 2~3개 단위 TF-IDF + 코사인 유사도)
   - recommend_by_text: 요청 글 → Skill
   - recommend_similar: Skill → Skill
3. 봇 장착 + 사용자 활동 로그 기반 개인화 추천

2번의 가중치와 기준값은 설계 문서 「유사도 계산 방식」을 따릅니다.
"""

import math
from collections import Counter

from sklearn.feature_extraction.text import TfidfVectorizer

from .contracts import RecommendationCandidate, RecommendationItem

ACTION_WEIGHTS: dict[str, float] = {
    'view': 1.0,
    'like': 3.0,
    'bookmark': 3.5,
    'install': 5.0,
    'execute': 4.0,
}

# 필드 묶음별 유사도 가중치
TEXT_TO_SKILL_WEIGHTS = {'text': 0.6, 'tags': 0.4}
SKILL_TO_SKILL_WEIGHTS = {'text': 0.5, 'tags': 0.3, 'meta': 0.2}

# 최종 점수 = 0.6 × 유사도 + 0.25 × 평점 점수 + 0.15 × 인기 점수
SIMILARITY_WEIGHT, RATING_WEIGHT, POPULARITY_WEIGHT = 0.6, 0.25, 0.15
MIN_SIMILARITY = 0.2  # 이보다 낮으면 후보에서 뺌
SIMILAR_FOUND_THRESHOLD = 0.5  # 이 이상이면 "비슷한 Skill이 이미 있어요"
BAYESIAN_REVIEW_COUNT = 5  # 베이지안 평균의 C
PERSONAL_CATEGORY_WEIGHT = 0.2  # 맞춤 추천: 관심 분야 비율(0~1)에 곱하는 값
PERSONAL_MAX_INTERESTS = 20  # 맞춤 추천: 비교에 쓰는 관심 Skill 수
SURVEY_MIN_SIMILARITY = 0.25  # 문답 추천: 운영 목적 문장과의 유사도가 이보다 낮으면 목적 연관으로 보지 않음
SURVEY_SIMILARITY_SCALE = 6.0  # 문답 추천: 유사도(0~1)를 점수에 더할 때 곱하는 값

# 추천 이유에 보여줄 카테고리 이름 (skills.json Category와 같은 이름)
CATEGORY_NAMES = {
    'moderation': '모더레이션',
    'utility': '유틸리티',
    'welcome': '웰컴 · 온보딩',
    'alert': '알림 · 공지',
    'analytics': '통계 · 분석',
}


def _popularity_score(c: RecommendationCandidate) -> float:
    return float(c.get('avg_rating', 0.0)) * 1.5 + math.log1p(c.get('use_count', 0))


def recommend_by_survey(
    survey: dict,
    candidates: list[RecommendationCandidate],
    top_k: int = 6,
) -> list[RecommendationItem]:
    """문답(서버 목적/선호 카테고리/위험도 제외) 기반 추천.

    운영 목적 문장은 단어 겹침 대신 TF-IDF 유사도로 비교하고,
    SURVEY_MIN_SIMILARITY보다 낮으면 목적과 관련 없는 Skill로 본다.
    목적이나 카테고리를 입력했는데 둘 다 맞지 않는 Skill은 결과에서 뺀다.
    """
    preferred_categories = {s.lower() for s in survey.get('preferred_categories', [])}
    purpose = (survey.get('purpose') or '').strip()
    exclude_high_risk = bool(survey.get('exclude_high_risk', False))

    pool = [
        c for c in candidates
        if not (exclude_high_risk and c.get('risk_level') == 'high')
    ]
    if purpose and pool:
        query = {'text': purpose, 'tags': purpose}
        similarities = _similarities(query, pool, TEXT_TO_SKILL_WEIGHTS)
    else:
        similarities = [0.0] * len(pool)
    has_condition = bool(purpose or preferred_categories)

    scored: list[RecommendationItem] = []
    for c, similarity in zip(pool, similarities):
        score = _popularity_score(c)
        reasons: list[str] = []
        if c['category_slug'].lower() in preferred_categories:
            score += 4.0
            reasons.append(f"선택하신 '{CATEGORY_NAMES.get(c['category_slug'], c['category_slug'])}' 카테고리 일치")
        if similarity >= SURVEY_MIN_SIMILARITY:
            score += similarity * SURVEY_SIMILARITY_SCALE
            reasons.append(f'운영 목적과 유사 (유사도 {similarity:.2f})')
        if not reasons:
            if has_condition:
                continue  # 입력한 조건과 관련 없는 Skill은 채워 넣지 않는다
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


def _split_tags(c: RecommendationCandidate) -> tuple[str, str]:
    """(태그를 뺀 설명, 태그). tags 필드가 없으면 설명 마지막 줄의 '#강퇴 #멤버'를 태그로 본다."""
    body, _, last = c['description'].rpartition('\n')
    if not last.startswith('#'):
        body, last = c['description'], ''
    tags = c.get('tags')
    return body, ' '.join(tags) if tags else last.replace('#', ' ')


def _skill_fields(c: RecommendationCandidate) -> dict[str, str]:
    description, tags = _split_tags(c)
    meta = ' '.join([c['category_slug'], *c.get('required_tools', [])])
    return {
        'text': f"{c['name']} {description}".replace('_', ' '),
        'tags': tags,
        'meta': meta.replace('_', ' '),
    }


def _similarity_rows(
    queries: list[dict[str, str]],
    candidates: list[RecommendationCandidate],
    weights: dict[str, float],
) -> list[list[float]]:
    """필드 묶음마다 TF-IDF 코사인 유사도를 구해 가중치를 곱해 더한다. 질의마다 한 줄씩 돌려준다."""
    fields = [_skill_fields(c) for c in candidates]
    totals = [[0.0] * len(candidates) for _ in queries]
    for name, weight in weights.items():
        texts = [f[name] for f in fields]
        if not any(q[name].strip() for q in queries) or not any(t.strip() for t in texts):
            continue
        vectorizer = TfidfVectorizer(analyzer='char_wb', ngram_range=(2, 3))
        matrix = vectorizer.fit_transform(texts)
        # TF-IDF 벡터는 길이가 1로 맞춰져 있어 내적이 곧 코사인 유사도다
        scores = (vectorizer.transform([q[name] for q in queries]) @ matrix.T).toarray()
        totals = [
            [total + weight * float(score) for total, score in zip(row, score_row)]
            for row, score_row in zip(totals, scores)
        ]
    return totals


def _similarities(
    query: dict[str, str],
    candidates: list[RecommendationCandidate],
    weights: dict[str, float],
) -> list[float]:
    """질의 하나와 모든 후보의 유사도."""
    return _similarity_rows([query], candidates, weights)[0]


def _review_count(c: RecommendationCandidate) -> int:
    """review_count가 안 넘어오면, 평점이 있을 때 리뷰가 1개인 것으로 본다."""
    return c.get('review_count', 1 if c.get('avg_rating') else 0)


def _quality_scores(candidates: list[RecommendationCandidate]) -> list[float]:
    """0.25 × 평점 점수(베이지안 평균 ÷ 5) + 0.15 × 인기 점수(사용 횟수 log 비율)."""
    counts = [_review_count(c) for c in candidates]
    ratings = [float(c.get('avg_rating', 0.0)) for c in candidates]
    total_reviews = sum(counts)
    overall = sum(r * n for r, n in zip(ratings, counts)) / total_reviews if total_reviews else 0.0
    max_use = max((c.get('use_count', 0) for c in candidates), default=0)

    scores = []
    for c, rating, count in zip(candidates, ratings, counts):
        bayesian = (BAYESIAN_REVIEW_COUNT * overall + count * rating) / (BAYESIAN_REVIEW_COUNT + count)
        popularity = math.log1p(c.get('use_count', 0)) / math.log1p(max_use) if max_use else 0.0
        scores.append(RATING_WEIGHT * bayesian / 5 + POPULARITY_WEIGHT * popularity)
    return scores


def _rank(
    candidates: list[RecommendationCandidate],
    similarities: list[float],
    top_k: int,
    reason_for,
) -> list[RecommendationItem]:
    """유사도 기준을 넘은 Skill만 최종 점수 순으로 정렬한다. reason_for(후보, 유사도) → 추천 이유."""
    scored: list[RecommendationItem] = [
        {
            'skill_id': c['id'],
            'score': round(SIMILARITY_WEIGHT * similarity + quality, 3),
            'reason': reason_for(c, similarity),
        }
        for c, similarity, quality in zip(candidates, similarities, _quality_scores(candidates))
        if similarity >= MIN_SIMILARITY
    ]
    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:top_k]


def recommend_similar(
    target_skill_id: int,
    candidates: list[RecommendationCandidate],
    top_k: int = 5,
    installed_skill_ids: list[int] | None = None,
) -> list[RecommendationItem]:
    """특정 Skill과 이름·설명·태그·카테고리·Tool이 비슷한 Skill 추천. 이미 장착한 Skill은 뺀다."""
    target = next((c for c in candidates if c['id'] == target_skill_id), None)
    if target is None:
        return []

    similarities = _similarities(_skill_fields(target), candidates, SKILL_TO_SKILL_WEIGHTS)
    excluded = {target_skill_id, *(installed_skill_ids or [])}
    similarities = [0.0 if c['id'] in excluded else s for c, s in zip(candidates, similarities)]

    def reason_for(c: RecommendationCandidate, _similarity: float) -> str:
        if c['category_slug'] == target['category_slug']:
            return '같은 카테고리의 비슷한 Skill'
        return '설명 및 사용 Tool 유사도 기반 추천'

    return _rank(candidates, similarities, top_k, reason_for)


def recommend_personal(
    preferred_tags: list[str],
    installed_skill_ids: list[int],
    activity_logs: list[dict],
    candidates: list[RecommendationCandidate],
    top_k: int = 6,
    interest_skills: list[RecommendationCandidate] | None = None,
    excluded_skill_ids: list[int] | None = None,
) -> list[RecommendationItem]:
    """장착·활동·실행한 Skill(관심 Skill)과 내용이 비슷한 Skill을 먼저 추천한다.

    점수 = 0.6 × 관심 Skill과의 유사도 + 0.2 × 관심 분야 비율 + 평점·인기 점수.
    interest_skills에는 비공개 등 후보에 없는 관심 Skill 정보를 넣는다.
    excluded_skill_ids는 내가 만든 Skill처럼 장착하지 않았어도 추천에서 뺄 Skill이다.
    """
    known = {c['id']: c for c in [*candidates, *(interest_skills or [])]}
    interest: Counter[int] = Counter()
    for skill_id in installed_skill_ids:
        interest[skill_id] += ACTION_WEIGHTS['install']
    for log in activity_logs:
        interest[log.get('skill_id')] += ACTION_WEIGHTS.get(log.get('action_type', ''), 1.0)
    top_interest = [(known[i], w) for i, w in interest.most_common() if i in known][:PERSONAL_MAX_INTERESTS]

    category_affinity: Counter[str] = Counter({tag.lower(): 2.0 for tag in preferred_tags})
    for skill, weight in top_interest:
        category_affinity[skill['category_slug'].lower()] += weight
    max_affinity = max(category_affinity.values(), default=1.0)

    # 후보마다 가장 가까운 관심 Skill 하나를 고른다. 많이 쓴 Skill일수록 비중이 크다.
    closest: list[tuple[float, str]] = [(0.0, '')] * len(candidates)
    rows = _similarity_rows([_skill_fields(s) for s, _ in top_interest], candidates, SKILL_TO_SKILL_WEIGHTS)
    for (skill, weight), row in zip(top_interest, rows):
        ratio = math.sqrt(weight / top_interest[0][1])
        for i, (c, similarity) in enumerate(zip(candidates, row)):
            if c['id'] != skill['id'] and similarity >= MIN_SIMILARITY:
                closest[i] = max(closest[i], (ratio * similarity, skill['name']))

    excluded = {*installed_skill_ids, *(excluded_skill_ids or [])}
    scored: list[RecommendationItem] = []
    for c, (similarity, source), quality in zip(candidates, closest, _quality_scores(candidates)):
        if c['id'] in excluded:
            continue
        slug = c['category_slug']
        affinity = category_affinity.get(slug.lower(), 0.0) / max_affinity
        if source:
            reason = f"내가 쓴 '{source}' Skill과 비슷한 기능"
        elif affinity:
            reason = f"최근 관심/활동이 많은 '{CATEGORY_NAMES.get(slug, slug)}' 분야 추천"
        else:
            reason = '내 봇에 아직 없는 인기 검증 Skill'
        score = SIMILARITY_WEIGHT * similarity + PERSONAL_CATEGORY_WEIGHT * affinity + quality
        scored.append({'skill_id': c['id'], 'score': round(score, 3), 'reason': reason})

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:top_k]


def recommend_by_text(
    request_text: str,
    candidates: list[RecommendationCandidate],
    top_k: int = 3,
) -> list[RecommendationItem]:
    """자연어 요청 글과 비슷한 Skill 추천. 화면에는 상위 3개, 생성 프롬프트에는 상위 5개(top_k=5)를 쓴다.

    요청은 한국어 문장이고 Tool 이름은 영어라 카테고리·Tool은 비교하지 않는다.
    """
    if not request_text.strip() or not candidates:
        return []

    query = {'text': request_text, 'tags': request_text}
    similarities = _similarities(query, candidates, TEXT_TO_SKILL_WEIGHTS)

    def reason_for(_c: RecommendationCandidate, similarity: float) -> str:
        if similarity >= SIMILAR_FOUND_THRESHOLD:
            return '비슷한 Skill이 이미 있어요'
        return '요청 내용과 비슷한 Skill'

    return _rank(candidates, similarities, top_k, reason_for)


# ---------------------------------------------------------------------------
# 커뮤니티(Skill 공유 허브) 연결
# ---------------------------------------------------------------------------

HUB_SEARCH_TOP_K = 10


def search_hub(
    query: str,
    candidates: list[RecommendationCandidate],
    top_k: int = HUB_SEARCH_TOP_K,
    installed_skill_ids: list[int] | None = None,
) -> list[RecommendationItem]:
    """자연어로 공개 Skill 허브를 검색한다 (예: "신입 오래된 사람 정리하는 거").

    candidates에는 View가 공개(활성) Skill만 넣어 준다. 점수 방식은 recommend_by_text와 같고,
    이미 내 봇에 장착한 Skill은 뺀다.
    """
    installed = set(installed_skill_ids or [])
    available = [c for c in candidates if c['id'] not in installed]
    return recommend_by_text(query, available, top_k=top_k)


def recommend_after_install(
    installed_skill_id: int,
    candidates: list[RecommendationCandidate],
    installed_skill_ids: list[int] | None = None,
    top_k: int = 3,
) -> list[RecommendationItem]:
    """허브에서 Skill을 가져와 장착한 직후 "이것도 같이 써 보세요" 추천.

    가져온 Skill과 비슷한 Skill 중 아직 장착하지 않은 것을 고른다 (recommend_similar 재사용).
    """
    items = recommend_similar(
        installed_skill_id,
        candidates,
        top_k=top_k,
        installed_skill_ids=installed_skill_ids,
    )
    for item in items:
        item['reason'] = f"가져온 Skill과 함께 쓰기 좋아요 · {item['reason']}"
    return items


# ---------------------------------------------------------------------------
# 반복 패턴 감지 (「형식·검증 규칙」 ⑤)
# ---------------------------------------------------------------------------

PATTERN_DAYS = 7      # 기간
PATTERN_MIN_COUNT = 3  # 횟수
PATTERN_MESSAGE = '자주 만드는 작업이에요. Skill로 저장해 둘까요?'


def _as_datetime(value, like=None):
    """datetime 또는 ISO 문자열을 datetime으로 바꾼다.

    like(기준 시각)와 시간대 정보 유무가 다르면 UTC로 맞춰 비교할 수 있게 한다.
    """
    from datetime import datetime, timezone

    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if like is not None:
        if like.tzinfo is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        elif like.tzinfo is None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def detect_repeated_patterns(
    generation_logs: list[dict],
    saved_tool_sequences: list[list[str]],
    now,
    days: int = PATTERN_DAYS,
    min_count: int = PATTERN_MIN_COUNT,
) -> list[dict]:
    """같은 사용자가 같은 Tool 순서를 반복해서 만들었는지 찾는다.

    generation_logs: 한 사용자의 AgentGenerationLog 목록
        [{'tool_sequence': [...], 'created_at': datetime 또는 ISO 문자열,
          'status': 'success', 'generated_skill_id': None}]
    saved_tool_sequences: 이미 저장·장착한 Skill들의 Tool 순서 (같으면 제안하지 않음)
    now: 기준 시각 (datetime, created_at과 같은 시간대)

    조건: 최근 days일 안에, 저장하지 않은 성공 기록 중 Tool 순서(인자 무시)가 완전히 같은 것이
    min_count번 이상. 반환: [{'tool_sequence': [...], 'count': 3, 'message': '...'}] (많은 순)
    """
    from datetime import timedelta

    since = now - timedelta(days=days)
    saved = {tuple(seq) for seq in saved_tool_sequences}
    counts: Counter[tuple[str, ...]] = Counter()
    for log in generation_logs:
        if log.get('status', 'success') != 'success' or log.get('generated_skill_id'):
            continue
        created_at = _as_datetime(log.get('created_at'), like=since)
        sequence = tuple(log.get('tool_sequence') or [])
        if not sequence or created_at is None or created_at < since:
            continue
        if sequence not in saved:
            counts[sequence] += 1

    return [
        {'tool_sequence': list(sequence), 'count': count, 'message': PATTERN_MESSAGE}
        for sequence, count in counts.most_common()
        if count >= min_count
    ]
