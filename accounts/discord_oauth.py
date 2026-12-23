"""Discord OAuth2 로그인 및 관리 가능 서버(소유·관리자·서버 관리 권한) 조회 헬퍼."""

from __future__ import annotations

import re
import secrets
from typing import Any
from urllib.parse import urlencode

import requests
from allauth.socialaccount.models import SocialAccount
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction

DISCORD_AUTHORIZE_URL = 'https://discord.com/oauth2/authorize'
DISCORD_TOKEN_URL = 'https://discord.com/api/v10/oauth2/token'
DISCORD_ME_URL = 'https://discord.com/api/v10/users/@me'
DISCORD_GUILDS_URL = 'https://discord.com/api/v10/users/@me/guilds'

DISCORD_PROVIDER = 'discord'
DISCORD_OAUTH_SCOPES = 'identify guilds'
STATE_SALT = 'skillcord.discord.oauth.state'
STATE_MAX_AGE_SECONDS = 600

# Discord Permission bit flags
PERMISSION_ADMINISTRATOR = 0x8
PERMISSION_MANAGE_GUILD = 0x20

User = get_user_model()


class DiscordOAuthError(Exception):
    """Discord OAuth 처리 중 발생한 사용자 안내 가능한 오류."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def is_discord_oauth_configured() -> bool:
    return bool(
        getattr(settings, 'DISCORD_CLIENT_ID', '')
        and getattr(settings, 'DISCORD_CLIENT_SECRET', '')
        and getattr(settings, 'DISCORD_REDIRECT_URI', '')
    )


def sanitize_redirect_path(raw: str | None) -> str:
    if isinstance(raw, str) and raw.startswith('/') and not raw.startswith('//'):
        return raw
    return '/'


def sign_oauth_state(redirect_path: str = '/') -> str:
    payload = {
        'n': secrets.token_urlsafe(12),
        'r': sanitize_redirect_path(redirect_path),
    }
    return signing.dumps(payload, salt=STATE_SALT)


def verify_oauth_state(state: str) -> str:
    """서명된 state를 검증하고 안전한 redirect 경로를 반환합니다."""
    if not state:
        raise DiscordOAuthError('OAuth state 값이 없습니다. 다시 로그인해 주세요.', status_code=400)
    try:
        payload = signing.loads(state, salt=STATE_SALT, max_age=STATE_MAX_AGE_SECONDS)
    except signing.SignatureExpired as exc:
        raise DiscordOAuthError('로그인 요청이 만료되었습니다. 다시 시도해 주세요.', status_code=400) from exc
    except signing.BadSignature as exc:
        raise DiscordOAuthError('유효하지 않은 로그인 요청입니다.', status_code=400) from exc
    return sanitize_redirect_path(payload.get('r'))


def build_authorize_url(state: str) -> str:
    params = {
        'client_id': settings.DISCORD_CLIENT_ID,
        'redirect_uri': settings.DISCORD_REDIRECT_URI,
        'response_type': 'code',
        'scope': DISCORD_OAUTH_SCOPES,
        'state': state,
    }
    return f'{DISCORD_AUTHORIZE_URL}?{urlencode(params)}'


def _has_manage_permission(raw_guild: dict[str, Any]) -> bool:
    """소유자이거나 ADMINISTRATOR(0x8) 또는 MANAGE_GUILD(0x20) 권한이 있는지 판별."""
    if raw_guild.get('owner') is True:
        return True
    raw_perms = raw_guild.get('permissions_new') or raw_guild.get('permissions') or '0'
    try:
        perms = int(raw_perms)
    except (TypeError, ValueError):
        return False
    return bool(perms & (PERMISSION_ADMINISTRATOR | PERMISSION_MANAGE_GUILD))


def filter_manageable_guilds(raw_guilds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """본인이 소유하거나 관리 권한이 있는 서버만 추출해 정렬합니다."""
    manageable: list[dict[str, Any]] = []
    for g in raw_guilds or []:
        if not isinstance(g, dict):
            continue
        gid = str(g.get('id') or '').strip()
        name = str(g.get('name') or '').strip()
        if not gid or not name:
            continue
        if not _has_manage_permission(g):
            continue
        manageable.append(
            {
                'id': gid,
                'name': name,
                'icon': g.get('icon') or '',
                'owner': bool(g.get('owner')),
            }
        )
    manageable.sort(key=lambda item: (not item['owner'], item['name'].lower()))
    return manageable


def exchange_code_for_token(code: str) -> str:
    try:
        res = requests.post(
            DISCORD_TOKEN_URL,
            data={
                'client_id': settings.DISCORD_CLIENT_ID,
                'client_secret': settings.DISCORD_CLIENT_SECRET,
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': settings.DISCORD_REDIRECT_URI,
            },
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            timeout=10,
        )
    except requests.RequestException as exc:
        raise DiscordOAuthError('Discord 인증 서버에 연결하지 못했습니다.', status_code=502) from exc

    if res.status_code != 200:
        raise DiscordOAuthError('Discord 인증 코드 교환에 실패했습니다. 다시 시도해 주세요.', status_code=400)
    access_token = res.json().get('access_token')
    if not access_token:
        raise DiscordOAuthError('Discord 액세스 토큰을 받지 못했습니다.', status_code=502)
    return str(access_token)


def fetch_discord_user(access_token: str) -> dict[str, Any]:
    try:
        res = requests.get(
            DISCORD_ME_URL,
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=10,
        )
    except requests.RequestException as exc:
        raise DiscordOAuthError('Discord 사용자 정보를 불러오지 못했습니다.', status_code=502) from exc

    if res.status_code != 200:
        raise DiscordOAuthError('Discord 사용자 정보 조회에 실패했습니다.', status_code=502)
    data = res.json()
    if not data.get('id'):
        raise DiscordOAuthError('올바른 Discord 계정 정보를 받지 못했습니다.', status_code=502)
    return data


def fetch_discord_guilds(access_token: str) -> list[dict[str, Any]]:
    try:
        res = requests.get(
            DISCORD_GUILDS_URL,
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=10,
        )
    except requests.RequestException as exc:
        raise DiscordOAuthError('Discord 서버 목록을 불러오지 못했습니다.', status_code=502) from exc

    if res.status_code != 200:
        raise DiscordOAuthError('Discord 서버 목록 조회에 실패했습니다.', status_code=502)
    raw = res.json()
    return filter_manageable_guilds(raw if isinstance(raw, list) else [])


def _generate_unique_username(discord_id: str, discord_username: str) -> str:
    slug = re.sub(r'[^a-zA-Z0-9_]+', '_', (discord_username or '').lower()).strip('_')
    base = f'dc_{slug}' if slug else f'dc_{discord_id}'
    base = base[:120]
    candidate = base
    suffix = 1
    while User.objects.filter(username=candidate).exists():
        candidate = f'{base[:110]}_{suffix}'
        suffix += 1
    return candidate


def get_discord_social_account(user) -> SocialAccount | None:
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    return SocialAccount.objects.filter(user=user, provider=DISCORD_PROVIDER).first()


@transaction.atomic
def find_or_create_discord_user(
    discord_user: dict[str, Any],
    manageable_guilds: list[dict[str, Any]],
) -> tuple[Any, bool]:
    """Discord uid로 기존 계정을 찾거나 없으면 신규 회원가입을 진행합니다.

    재로그인 시 사용자가 내 정보 화면에서 직접 수정한 nickname은 덮어쓰지 않습니다.
    """
    discord_id = str(discord_user['id']).strip()
    discord_username = str(discord_user.get('username') or discord_id).strip()
    global_name = str(discord_user.get('global_name') or '').strip()
    extra_data = {
        'id': discord_id,
        'username': discord_username,
        'global_name': global_name,
        'avatar': discord_user.get('avatar') or '',
        'guilds': manageable_guilds,
    }

    social = SocialAccount.objects.select_related('user').filter(
        provider=DISCORD_PROVIDER,
        uid=discord_id,
    ).first()
    if social is not None:
        social.extra_data = extra_data
        social.save(update_fields=['extra_data'])
        return social.user, False

    username = _generate_unique_username(discord_id, discord_username)
    initial_nickname = (global_name or discord_username)[:50]
    user = User(
        username=username,
        nickname=initial_nickname,
        email='',
    )
    user.set_unusable_password()
    user.save()

    SocialAccount.objects.create(
        user=user,
        provider=DISCORD_PROVIDER,
        uid=discord_id,
        extra_data=extra_data,
    )
    return user, True
