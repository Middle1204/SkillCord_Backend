"""
자연어 요청 -> 선언형 Skill JSON 생성기 (팀원 구현 영역).
API Key가 미설정된 개발 초기에는 프론트/백엔드 연동을 위한 기본 Fallback 초안을 반환합니다.
"""

import json
from pathlib import Path
from typing import Optional

from .contracts import SkillDraft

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
        'steps': [
            {'order': 1, 'tool': 'get_members', 'args': {'limit': 50}},
            {'order': 2, 'tool': 'send_channel_message', 'args': {'summary': True}},
        ],
        'token_usage': 0,
    }


def generate_skill(
    user_prompt: str,
    allowed_tools: list[dict[str, str]],
    api_key: str = '',
    base_url: Optional[str] = None,
    model: str = 'gpt-4o-mini',
) -> SkillDraft:
    """자연어 요청을 분석해 선언형 Skill 초안을 생성합니다."""
    if not api_key:
        return _fallback_draft(user_prompt)

    from openai import OpenAI  # lazy import so tests work without openai installed

    client_kwargs = {'api_key': api_key}
    if base_url:
        client_kwargs['base_url'] = base_url
    client = OpenAI(**client_kwargs)

    system_prompt = _load_system_prompt()
    tools_text = json.dumps(allowed_tools, ensure_ascii=False)
    response = client.chat.completions.create(
        model=model,
        response_format={'type': 'json_object'},
        messages=[
            {'role': 'system', 'content': f'{system_prompt}\n\nAllowed Tools:\n{tools_text}'},
            {'role': 'user', 'content': user_prompt},
        ],
        temperature=0.2,
    )
    content = response.choices[0].message.content or '{}'
    parsed = json.loads(content)
    parsed['token_usage'] = getattr(response.usage, 'total_tokens', 0) if response.usage else 0
    return parsed
