"""
Skill 리뷰 요약 (커뮤니티 · 선택 기능).

LLM 키가 있으면 리뷰를 한두 문장으로 요약하고, 없거나 실패하면 규칙 기반 요약을 돌려준다.
Django를 import하지 않는다. View가 리뷰를 [{'rating': 5, 'title': '...', 'content': '...'}]로 넘겨준다.
"""

import re
from collections import Counter
from typing import Optional

from ._llm_client import (
    AUTH_REQUIRED_MESSAGE,
    ERROR_LLM_AUTH,
    create_openai_client,
    is_llm_auth_error,
)

MIN_REVIEWS = 3       # 이보다 적으면 요약하지 않음
MAX_REVIEWS_TO_LLM = 30
MAX_CHARS_PER_REVIEW = 300

# 요약에 의미가 없는 흔한 말
_STOPWORDS = {
    '너무', '정말', '진짜', '좋아요', '좋습니다', '좋네요', '있어요', '있습니다', '합니다',
    '해요', '하고', '그리고', '근데', '같아요', '이거', '그냥', '조금', '많이', 'skill', '스킬',
}


def _keywords(reviews: list[dict], limit: int = 3) -> list[str]:
    words: Counter[str] = Counter()
    for review in reviews:
        text = f"{review.get('title', '')} {review.get('content', '')}"
        for word in re.findall(r'[가-힣a-zA-Z]{2,}', text.lower()):
            if word not in _STOPWORDS:
                words[word] += 1
    return [w for w, n in words.most_common() if n >= 2][:limit]


def _rule_summary(reviews: list[dict]) -> str:
    ratings = [r.get('rating') for r in reviews if isinstance(r.get('rating'), (int, float))]
    average = sum(ratings) / len(ratings) if ratings else 0.0
    positive = sum(1 for r in ratings if r >= 4)
    negative = sum(1 for r in ratings if r <= 2)
    summary = f'리뷰 {len(reviews)}개, 평균 {average:.1f}점. 좋게 본 리뷰 {positive}개, 아쉽다는 리뷰 {negative}개.'
    keywords = _keywords(reviews)
    if keywords:
        summary += ' 자주 나온 말: ' + ', '.join(keywords) + '.'
    return summary


def summarize_reviews(
    reviews: list[dict],
    api_key: str = '',
    base_url: Optional[str] = None,
    model: str = 'gpt-4o-mini',
) -> dict:
    """리뷰를 요약한다.

    반환: {'summary': str, 'source': 'llm' | 'rule' | 'none', 'review_count': int, 'token_usage': int}
    리뷰가 MIN_REVIEWS개보다 적으면 summary는 빈 문자열(source 'none')이다.
    """
    reviews = [r for r in reviews if isinstance(r, dict)]
    result = {'summary': '', 'source': 'none', 'review_count': len(reviews), 'token_usage': 0}
    if len(reviews) < MIN_REVIEWS:
        return result

    result.update(summary=_rule_summary(reviews), source='rule')
    if not api_key:
        return result

    try:
        client = create_openai_client(api_key=api_key, base_url=base_url)
        lines = [
            f"- {r.get('rating', '?')}점: {r.get('title', '')} / {str(r.get('content', ''))[:MAX_CHARS_PER_REVIEW]}"
            for r in reviews[:MAX_REVIEWS_TO_LLM]
        ]
        response = client.chat.completions.create(
            model=model,
            temperature=0.2,
            messages=[
                {
                    'role': 'system',
                    'content': '디스코드 봇 Skill의 사용자 리뷰를 한국어 두 문장 이내로 요약하세요. '
                    '좋은 점과 아쉬운 점을 하나씩, 리뷰에 없는 내용은 쓰지 마세요.',
                },
                {'role': 'user', 'content': '\n'.join(lines)},
            ],
        )
        text = (response.choices[0].message.content or '').strip()
        if text:
            result.update(summary=text, source='llm')
        if response.usage:
            result['token_usage'] = getattr(response.usage, 'total_tokens', 0)
    except Exception as exc:  # LLM이 실패해도 규칙 기반 요약을 돌려준다
        if is_llm_auth_error(exc):
            result['error_code'] = ERROR_LLM_AUTH
            result['warning'] = AUTH_REQUIRED_MESSAGE
    return result
