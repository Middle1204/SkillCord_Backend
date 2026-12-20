"""
OpenAI / GMS 호환 클라이언트 생성 및 인증 예외 판별 공통 헬퍼.
"""

import os
from typing import Optional

ERROR_LLM_AUTH = 'LLM_AUTH_REQUIRED'
AUTH_REQUIRED_MESSAGE = (
    'LLM API 키가 만료되었거나 유효하지 않습니다. 유효한 API 키 설정이 필요합니다.'
)


def create_openai_client(api_key: str, base_url: Optional[str] = None):
    """빈 OPENAI_BASE_URL 환경변수로 인한 프로토콜 오류를 막고 OpenAI 클라이언트를 생성한다."""
    if os.environ.get('OPENAI_BASE_URL') == '':
        os.environ.pop('OPENAI_BASE_URL', None)

    from openai import OpenAI  # lazy import so tests work without openai installed

    client_kwargs = {'api_key': api_key}
    if base_url:
        client_kwargs['base_url'] = base_url
    return OpenAI(**client_kwargs)


def is_llm_auth_error(exc: Exception) -> bool:
    """만료되었거나 잘못된 API 키로 인한 인증/권한 실패인지 판별한다."""
    status_code = getattr(exc, 'status_code', None)
    if status_code in (401, 403):
        return True
    if type(exc).__name__ in ('AuthenticationError', 'PermissionDeniedError'):
        return True
    lowered = str(exc).lower()
    return (
        'invalid_api_key' in lowered
        or 'incorrect api key' in lowered
        or ('expired' in lowered and ('key' in lowered or 'token' in lowered))
    )
