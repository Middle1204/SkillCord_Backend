"""
자연어 요청 -> 선언형 Skill JSON 생성기 (팀원 구현 영역).
API Key가 미설정된 개발 초기에는 프론트/백엔드 연동을 위한 기본 Fallback 초안을 반환합니다.
"""

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from ._llm_client import (
    AUTH_REQUIRED_MESSAGE,
    ERROR_LLM_AUTH,
    create_openai_client,
    is_llm_auth_error,
)
from .contracts import SkillDraft
from .skill_validator import (
    ERROR_INVALID_ARGS,
    ERROR_TOO_MANY_STEPS,
    ERROR_UNKNOWN_TOOL,
    find_step_errors,
)

# 다시 만들기 횟수 (v2 05 문서 기준 최대 1회). 파싱 실패와 검증 실패가 이 횟수를 함께 쓴다
MAX_PARSE_RETRIES = 1
MAX_SIMILAR_SKILLS = 5  # 프롬프트에 넣는 비슷한 Skill 수 (설계 문서 「유사도 계산 방식」 5번)

# 에러 코드
ERROR_PARSE_FAILED = 'PARSE_FAILED'      # 재시도 후에도 JSON 객체를 못 받음
ERROR_EMPTY_STEPS = 'EMPTY_STEPS'        # JSON은 받았지만 steps가 비어 있음
ERROR_LLM_CALL = 'LLM_CALL_FAILED'       # API 호출 자체가 실패 (키, 네트워크, 한도)
ERROR_UNSUPPORTED = 'UNSUPPORTED_REQUEST'
# 검증 실패 코드(UNKNOWN_TOOL / INVALID_ARGS)는 skill_validator와 같은 값을 쓴다

# 사용자에게 보여줄 한 줄 요약 (「Agent 흐름·에러 처리」 에러 대응표)
VALIDATION_SUMMARY = {
    ERROR_UNKNOWN_TOOL: '지원하지 않는 기능이 들어 있어 Skill을 만들지 못했어요.',
    ERROR_INVALID_ARGS: '요청 내용 중 일부를 이해하지 못해 Skill을 만들지 못했어요.',
    ERROR_TOO_MANY_STEPS: '단계가 너무 많은 요청이에요. 나눠서 요청해 주세요.',
}  # 허용 Tool로는 만들 수 없는 요청 (재시도하지 않음)

MAX_TAGS = 5  # 생성 Skill에 붙이는 태그 최대 수
CATEGORY_SLUGS = ('moderation', 'utility', 'welcome', 'analytics', 'alert')  # 프롬프트 규칙 2와 같은 값
DEFAULT_CATEGORY = 'utility'
DEFAULT_NAME = 'generated_skill'
MAX_NAME_LENGTH = 100


class SkillGenerationError(Exception):
    """Skill 생성 실패. code는 위 에러 코드 중 하나, token_usage는 실패까지 쓴 토큰 수."""

    def __init__(self, code: str, message: str, token_usage: int = 0):
        super().__init__(f'[{code}] {message}')
        self.code = code
        self.message = message
        self.token_usage = token_usage


PROMPT_PATH = Path(__file__).resolve().parent / 'prompts' / 'skill_system.txt'


def _load_system_prompt() -> str:
    if PROMPT_PATH.exists():
        return PROMPT_PATH.read_text(encoding='utf-8')
    return (
        'You generate declarative Discord bot Skills as JSON using only the allowed tools.'
    )


KST = timezone(timedelta(hours=9))
_WEEKDAYS = '월화수목금토일'


def korea_today(now: Optional[datetime] = None) -> date:
    """한국 시간 기준 오늘 날짜. now는 시간대가 있는 시각이어야 한다."""
    return (now or datetime.now(KST)).astimezone(KST).date()


def build_date_context(today: date) -> str:
    """프롬프트에 넣는 오늘 날짜와 자주 쓰는 기간 값.

    LLM은 오늘 날짜를 모르고 날짜 계산도 자주 틀리므로, 계산이 끝난 값을 그대로 준다.
    after는 그 날짜부터, before는 그 날짜 전까지다 (실행기 filter_members_by_join_date 기준).
    """
    month_start = today.replace(day=1)
    last_month_start = (month_start - timedelta(days=1)).replace(day=1)
    periods = [
        ('오늘', f'after={today}'),
        ('최근 7일', f'after={today - timedelta(days=7)}'),
        ('최근 30일', f'after={today - timedelta(days=30)}'),
        ('이번 주', f'after={today - timedelta(days=today.weekday())}'),
        ('이번 달', f'after={month_start}'),
        ('지난달', f'after={last_month_start}, before={month_start}'),
        ('올해', f'after={today.replace(month=1, day=1)}'),
    ]
    lines = '\n'.join(f'- {name}: {value}' for name, value in periods)
    return f'오늘 날짜: {today} ({_WEEKDAYS[today.weekday()]}요일, 한국 시간)\n{lines}'


def _fallback_draft(user_prompt: str) -> SkillDraft:
    """LLM API 키 설정 전 통합 테스트용 기본 초안 생성기."""
    lowered = user_prompt.lower()
    if any(keyword in user_prompt for keyword in ('강퇴', '차단', '정리')) or 'kick' in lowered:
        return {
            'name': 'moderate_members_by_condition',
            'description': user_prompt.strip(),
            'category_slug': 'moderation',
            'tags': ['강퇴', '역할', '정리'],
            'steps': [
                {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '대상역할'}},
                {'order': 2, 'tool': 'request_user_approval', 'args': {'action': 'kick_member'}},
                {'order': 3, 'tool': 'kick_member', 'args': {'reason': '조건 충족'}},
            ],
            'token_usage': 0,
        }

    return {
        'name': 'lookup_server_members',
        'description': user_prompt.strip(),
        'category_slug': 'utility',
        'tags': ['멤버', '조회'],
        'steps': [
            {'order': 1, 'tool': 'get_members', 'args': {'limit': 50}},
            {'order': 2, 'tool': 'send_channel_message', 'args': {'summary': True}},
        ],
        'token_usage': 0,
    }


def _similar_skills_text(similar_skills: Optional[list[dict]]) -> str:
    """비슷한 Skill 목록을 프롬프트에 넣을 짧은 JSON 글로 바꾼다 (최대 5개)."""
    if not similar_skills:
        return ''
    brief = [
        {
            'name': s.get('name', ''),
            'description': s.get('description', ''),
            'steps': s.get('steps', []),
        }
        for s in similar_skills[:MAX_SIMILAR_SKILLS]
    ]
    return '\n\nSimilar Skills:\n' + json.dumps(brief, ensure_ascii=False)


def _normalize_tags(raw) -> list[str]:
    """LLM이 준 tags를 문자열 리스트로 정리한다. '#' 제거, 공백 제거, 중복 제거, 최대 MAX_TAGS개."""
    if isinstance(raw, str):
        raw = raw.replace(',', ' ').split()
    if not isinstance(raw, list):
        return []
    tags: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        tag = item.strip().lstrip('#').strip()
        if tag and tag not in tags:
            tags.append(tag[:30])
        if len(tags) == MAX_TAGS:
            break
    return tags


_CODE_FENCE = re.compile(r'^\s*```[a-zA-Z]*\s*\n?(.*?)\n?\s*```\s*$', re.DOTALL)


def _parse_draft(content: Optional[str]) -> Optional[dict]:
    """LLM 응답을 dict로 바꾼다. JSON 객체가 아니면 None.

    ```json ... ``` 코드블록으로 감싸 오거나 앞뒤에 설명 글이 붙어도 가운데 JSON 객체를 읽는다.
    """
    text = (content or '').strip()
    fence = _CODE_FENCE.match(text)
    if fence:
        text = fence.group(1).strip()
    candidates = [text]
    start, end = text.find('{'), text.rfind('}')
    if 0 <= start < end and (start, end) != (0, len(text) - 1):
        candidates.append(text[start:end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _normalize_steps(steps: list) -> list:
    """order 순으로 정렬하고 1부터 다시 번호를 매긴다. order가 없으면 원래 위치 순서를 따른다."""
    indexed = list(enumerate(steps, start=1))
    indexed.sort(
        key=lambda pair: pair[1].get('order')
        if isinstance(pair[1], dict) and isinstance(pair[1].get('order'), int) and not isinstance(pair[1].get('order'), bool)
        else 10**6 + pair[0]
    )
    normalized = []
    for new_order, (_, step) in enumerate(indexed, start=1):
        if isinstance(step, dict):
            step = {**step, 'order': new_order}
        normalized.append(step)
    return normalized


def _normalize_name(raw) -> str:
    """Skill 이름을 snake_case 영문으로 맞춘다. 쓸 수 있는 글자가 없으면 DEFAULT_NAME."""
    name = re.sub(r'[^a-z0-9]+', '_', str(raw or '').lower()).strip('_')
    return name[:MAX_NAME_LENGTH] or DEFAULT_NAME


def _finalize_draft(parsed: dict, user_prompt: str) -> dict:
    """검증을 통과한 초안의 이름·설명·카테고리·태그를 저장할 수 있는 형태로 정리한다."""
    parsed['name'] = _normalize_name(parsed.get('name'))
    description = parsed.get('description')
    parsed['description'] = description.strip() if isinstance(description, str) and description.strip() else user_prompt.strip()
    slug = str(parsed.get('category_slug') or '').strip().lower()
    parsed['category_slug'] = slug if slug in CATEGORY_SLUGS else DEFAULT_CATEGORY
    parsed['tags'] = _normalize_tags(parsed.get('tags'))
    return parsed


def generate_skill(
    user_prompt: str,
    allowed_tools: list[dict[str, str]],
    api_key: str = '',
    base_url: Optional[str] = None,
    model: str = 'gpt-4o-mini',
    similar_skills: Optional[list[dict]] = None,
    today: Optional[date] = None,
) -> SkillDraft:
    """자연어 요청을 분석해 선언형 Skill 초안을 생성합니다.

    similar_skills: 비슷한 Skill(name, description, steps) 목록. 주면 프롬프트 참고용으로 넣는다.
    today: "최근 7일" 같은 표현의 기준 날짜. 안 주면 한국 시간 기준 오늘.
    실패하면 SkillGenerationError를 던진다
    (code: PARSE_FAILED / EMPTY_STEPS / LLM_CALL_FAILED / LLM_AUTH_REQUIRED / UNSUPPORTED_REQUEST).
    """
    if not api_key:
        return _fallback_draft(user_prompt)

    client = create_openai_client(api_key=api_key, base_url=base_url)

    system_prompt = _load_system_prompt()
    tools_text = json.dumps(allowed_tools, ensure_ascii=False)
    messages = [
        {
            'role': 'system',
            'content': f'{system_prompt}\n\n{build_date_context(today or korea_today())}\n\nAllowed Tools:\n{tools_text}'
            + _similar_skills_text(similar_skills),
        },
        {'role': 'user', 'content': user_prompt},
    ]

    total_tokens = 0
    for attempt in range(MAX_PARSE_RETRIES + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                response_format={'type': 'json_object'},
                messages=messages,
                temperature=0.2,
            )
        except Exception as exc:  # openai 예외 종류가 많아서 한 번에 받는다
            if is_llm_auth_error(exc):
                raise SkillGenerationError(
                    ERROR_LLM_AUTH, AUTH_REQUIRED_MESSAGE, total_tokens
                ) from exc
            raise SkillGenerationError(ERROR_LLM_CALL, str(exc), total_tokens) from exc

        total_tokens += getattr(response.usage, 'total_tokens', 0) if response.usage else 0
        content = response.choices[0].message.content
        parsed = _parse_draft(content)
        retry_note = '방금 응답은 올바른 JSON 객체가 아닙니다. 규칙에 맞는 JSON 객체만 다시 출력하세요.'
        last_error = (ERROR_PARSE_FAILED, 'AI 응답을 Skill 형식으로 읽지 못했습니다.')

        if parsed is not None:
            if parsed.get('cannot_build'):
                reason = str(parsed.get('reason') or '').strip()
                message = '지금 있는 기능으로는 만들 수 없는 요청이에요.'
                raise SkillGenerationError(
                    ERROR_UNSUPPORTED, f'{message} ({reason})' if reason else message, total_tokens
                )
            if not isinstance(parsed.get('steps'), list) or not parsed['steps']:
                # 빈 steps도 한 번 더 요청한다 (재시도 횟수는 파싱 실패·검증 실패와 공유)
                step_errors = [(ERROR_EMPTY_STEPS, 'steps가 비어 있습니다. 요청을 처리하는 단계를 1개 이상 넣으세요. '
                                'Allowed Tools로 처리할 수 없다면 cannot_build로 응답하세요.')]
            else:
                parsed['steps'] = _normalize_steps(parsed['steps'])
                step_errors = find_step_errors(parsed['steps'])
            if not step_errors:
                parsed = _finalize_draft(parsed, user_prompt)
                parsed['token_usage'] = total_tokens
                return parsed
            # 검증 실패: 오류 내용을 LLM에 알려 주고 다시 만든다 (재시도 횟수는 파싱 실패와 공유)
            code = step_errors[0][0]
            details = '\n'.join(f'- {message}' for _, message in step_errors)
            retry_note = f'방금 만든 Skill에 다음 문제가 있습니다. 고쳐서 JSON 객체만 다시 출력하세요.\n{details}'
            if code == ERROR_EMPTY_STEPS:
                last_error = (code, '요청을 처리할 수 있는 단계를 만들지 못했습니다.')
            else:
                last_error = (code, VALIDATION_SUMMARY.get(code, VALIDATION_SUMMARY[ERROR_INVALID_ARGS]))

        if attempt < MAX_PARSE_RETRIES:
            messages = messages + [
                {'role': 'assistant', 'content': content or ''},
                {'role': 'user', 'content': retry_note},
            ]

    raise SkillGenerationError(last_error[0], last_error[1], total_tokens)
