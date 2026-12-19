"""
자연어 요청 -> 선언형 Skill JSON 생성기 (팀원 구현 영역).
API Key가 미설정된 개발 초기에는 프론트/백엔드 연동을 위한 기본 Fallback 초안을 반환합니다.
"""

import json
from pathlib import Path
from typing import Optional

from ._llm_client import (
    AUTH_REQUIRED_MESSAGE,
    ERROR_LLM_AUTH,
    create_openai_client,
    is_llm_auth_error,
)
from .contracts import SkillDraft
from .skill_validator import ERROR_INVALID_ARGS, ERROR_UNKNOWN_TOOL, find_step_errors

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
}  # 허용 Tool로는 만들 수 없는 요청 (재시도하지 않음)

MAX_TAGS = 5  # 생성 Skill에 붙이는 태그 최대 수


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


def _parse_draft(content: Optional[str]) -> Optional[dict]:
    """LLM 응답을 dict로 바꾼다. JSON 객체가 아니면 None."""
    try:
        parsed = json.loads(content or '')
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def generate_skill(
    user_prompt: str,
    allowed_tools: list[dict[str, str]],
    api_key: str = '',
    base_url: Optional[str] = None,
    model: str = 'gpt-4o-mini',
    similar_skills: Optional[list[dict]] = None,
) -> SkillDraft:
    """자연어 요청을 분석해 선언형 Skill 초안을 생성합니다.

    similar_skills: 비슷한 Skill(name, description, steps) 목록. 주면 프롬프트 참고용으로 넣는다.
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
            'content': f'{system_prompt}\n\nAllowed Tools:\n{tools_text}'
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
                raise SkillGenerationError(
                    ERROR_EMPTY_STEPS, '요청을 처리할 수 있는 단계를 만들지 못했습니다.', total_tokens
                )
            step_errors = find_step_errors(parsed['steps'])
            if not step_errors:
                parsed['tags'] = _normalize_tags(parsed.get('tags'))
                parsed['token_usage'] = total_tokens
                return parsed
            # 검증 실패: 오류 내용을 LLM에 알려 주고 다시 만든다 (재시도 횟수는 파싱 실패와 공유)
            code = step_errors[0][0]
            details = '\n'.join(f'- {message}' for _, message in step_errors)
            retry_note = f'방금 만든 Skill에 다음 문제가 있습니다. 고쳐서 JSON 객체만 다시 출력하세요.\n{details}'
            last_error = (code, VALIDATION_SUMMARY.get(code, VALIDATION_SUMMARY[ERROR_INVALID_ARGS]))

        if attempt < MAX_PARSE_RETRIES:
            messages = messages + [
                {'role': 'assistant', 'content': content or ''},
                {'role': 'user', 'content': retry_note},
            ]

    raise SkillGenerationError(last_error[0], last_error[1], total_tokens)
