"""
선언형 Skill steps를 실제 Discord 서버(discord.Guild) 동작으로 실행하는 엔진.
ai_engine.contracts.ALLOWED_TOOLS 11종을 실제 discord.py API 호출로 매핑한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

import discord

KST = timezone(timedelta(hours=9))
PLACEHOLDER_VALUES = {
    '',
    '대상역할',
    '대상멤버ID',
    '대상채널ID',
    '입력메시지',
    '대상채널명',
    '대상카테고리명',
    '대상스레드명',
    '새이름',
    '입력별명',
    '입력사유',
    '입력색상',
    '입력주제',
}
MAX_DESTRUCTIVE_TARGETS = 25
MAX_DM_TARGETS = 10
MAX_PURGE_LIMIT = 100
MAX_TIMEOUT_MINUTES = 40320
MAX_SLASH_PARAMS = 10
# 멤버를 대상으로 하는 위험 Tool. 대상이 0명이면 승인을 요청하지 않는다
DESTRUCTIVE_TOOLS = {'kick_member', 'ban_member', 'remove_role', 'timeout_member'}

ApprovalCallback = Callable[[str, dict[str, Any]], Awaitable[bool]]


@dataclass(frozen=True)
class SlashParamSpec:
    """Skill steps에서 추론된 Discord 슬래시 명령어 인자 규격."""

    name: str
    config_key: str
    kind: str  # 'member' | 'role' | 'channel' | 'str' | 'int'
    description: str


@dataclass
class SkillExecutionResult:
    status: str  # 'success' | 'failed' | 'cancelled'
    requires_approval: bool = False
    summary: str = ''
    step_results: list[dict[str, Any]] = field(default_factory=list)


def sanitize_command_name(raw_name: str, fallback_id: Optional[int] = None) -> str:
    """Discord 슬래시 명령 이름 규칙(영문 소문자·한글·숫자·_- 1~32자)에 맞게 정규화한다."""
    cleaned = re.sub(r'[^a-z0-9가-힣_-]+', '_', (raw_name or '').strip().lower()).strip('_-')
    if not cleaned:
        return f'skill_{fallback_id}' if fallback_id else 'skill'
    return cleaned[:32]


MEMBER_SOURCE_TOOLS_FOR_ARGS = {
    'get_members',
    'get_member_by_id',
    'get_members_by_role',
    'filter_members_by_join_date',
}
DATA_SOURCE_TOOLS_FOR_ARGS = MEMBER_SOURCE_TOOLS_FOR_ARGS | {'get_roles', 'get_channels', 'get_server_info'}

_PARAM_CATALOG: dict[str, SlashParamSpec] = {
    'member': SlashParamSpec('member', 'user_id', 'member', '대상 멤버 (@유저)'),
    'role': SlashParamSpec('role', 'role_name', 'role', '대상 역할 (@역할)'),
    'channel': SlashParamSpec('channel', 'channel_id', 'channel', '대상 채널 (#채널)'),
    'message': SlashParamSpec('message', 'content', 'str', '전송할 메시지 내용'),
    'channel_name': SlashParamSpec('channel_name', 'channel_name', 'str', '생성할 채널 이름'),
    'category_name': SlashParamSpec('category_name', 'category_name', 'str', '카테고리 이름'),
    'thread_name': SlashParamSpec('thread_name', 'thread_name', 'str', '생성할 스레드 이름'),
    'new_name': SlashParamSpec('new_name', 'new_name', 'str', '변경할 새 이름'),
    'nickname': SlashParamSpec('nickname', 'nickname', 'str', '변경할 별명'),
    'reason': SlashParamSpec('reason', 'reason', 'str', '실행 사유'),
    'color': SlashParamSpec('color', 'color', 'str', '색상 HEX 코드 (예: #5865F2)'),
    'topic': SlashParamSpec('topic', 'topic', 'str', '채널 주제'),
    'limit': SlashParamSpec('limit', 'limit', 'int', '삭제할 메시지 개수 (1~100)'),
    'minutes': SlashParamSpec('minutes', 'minutes', 'int', '타임아웃 시간(분)'),
}

_PARAM_ORDER = list(_PARAM_CATALOG.keys())


def infer_slash_param_specs(
    steps: list[dict[str, Any]],
    custom_config: Optional[dict[str, Any]] = None,
) -> list[SlashParamSpec]:
    """Skill steps의 자리표시/미지정 인자를 분석해 Discord 슬래시 인자 스펙 목록을 추론한다."""
    config = custom_config or {}
    sorted_steps = sorted(steps or [], key=lambda s: s.get('order', 0))
    has_member_source = False
    has_data_source = False
    selected: list[str] = []

    def _add(param_name: str) -> None:
        if param_name in _PARAM_CATALOG and param_name not in selected:
            selected.append(param_name)

    for step in sorted_steps:
        tool_name = str(step.get('tool') or '')
        merged = _merge_custom_config(tool_name, step.get('args') or {}, config)
        raw_uid = str(merged.get('user_id') or '').strip()
        raw_cid = str(merged.get('channel_id') or '').strip()

        if tool_name in ('get_members_by_role', 'assign_role', 'remove_role', 'create_role', 'delete_role'):
            if _is_placeholder(merged.get('role_name')):
                _add('role')

        if tool_name in (
            'get_member_by_id',
            'assign_role',
            'remove_role',
            'kick_member',
            'ban_member',
            'timeout_member',
            'unban_member',
            'set_nickname',
            'send_dm',
        ):
            if raw_uid == '대상멤버ID' or (not has_member_source and _is_placeholder(raw_uid)):
                _add('member')

        if tool_name == 'create_text_channel' and bool(merged.get('private')):
            if raw_uid == '대상멤버ID' or (not has_member_source and _is_placeholder(raw_uid)):
                _add('member')

        if tool_name in ('send_channel_message', 'rename_channel', 'delete_channel', 'create_thread', 'pin_message', 'purge_messages'):
            if raw_cid == '대상채널ID':
                _add('channel')

        # 자유 텍스트 / 이름 / 사유 / 색상 / 주제 인자 자동 추론
        if tool_name in ('send_channel_message', 'send_dm'):
            raw_content = str(merged.get('content') or '').strip()
            wants_summary = bool(merged.get('summary'))
            if raw_content == '입력메시지' or (not wants_summary and not raw_content and not has_data_source):
                _add('message')

        if tool_name in ('create_text_channel', 'create_voice_channel'):
            if _is_placeholder(merged.get('channel_name')):
                _add('channel_name')
            if str(merged.get('category_name') or '').strip() == '대상카테고리명':
                _add('category_name')
            if str(merged.get('topic') or '').strip() == '입력주제':
                _add('topic')

        if tool_name == 'create_category' and _is_placeholder(merged.get('category_name')):
            _add('category_name')

        if tool_name == 'create_thread' and _is_placeholder(merged.get('thread_name')):
            _add('thread_name')

        if tool_name == 'rename_channel' and _is_placeholder(merged.get('new_name')):
            _add('new_name')

        if tool_name == 'set_nickname' and _is_placeholder(merged.get('nickname')):
            _add('nickname')

        if tool_name == 'create_role' and str(merged.get('color') or '').strip() == '입력색상':
            _add('color')

        if tool_name in ('kick_member', 'ban_member', 'timeout_member', 'unban_member', 'delete_channel', 'delete_role'):
            if str(merged.get('reason') or '').strip() == '입력사유':
                _add('reason')

        if tool_name == 'purge_messages' and not merged.get('limit'):
            _add('limit')

        if tool_name == 'timeout_member' and not merged.get('minutes'):
            _add('minutes')

        if tool_name in MEMBER_SOURCE_TOOLS_FOR_ARGS:
            has_member_source = True
        if tool_name in DATA_SOURCE_TOOLS_FOR_ARGS:
            has_data_source = True

    order_map = {name: idx for idx, name in enumerate(_PARAM_ORDER)}
    selected.sort(key=lambda p: order_map.get(p, 99))
    return [_PARAM_CATALOG[name] for name in selected[:MAX_SLASH_PARAMS]]


def infer_slash_params(
    steps: list[dict[str, Any]],
    custom_config: Optional[dict[str, Any]] = None,
) -> list[str]:
    """Skill steps의 자리표시/미지정 인자를 분석해 Discord 슬래시 인자 이름 목록을 추론한다."""
    return [spec.name for spec in infer_slash_param_specs(steps, custom_config)]


def _is_placeholder(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() in PLACEHOLDER_VALUES
    return False


def _merge_custom_config(
    tool_name: str,
    args: dict[str, Any],
    custom_config: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(args or {})
    if not custom_config:
        return merged

    if tool_name in ('send_channel_message', 'rename_channel', 'delete_channel', 'create_thread', 'pin_message', 'purge_messages'):
        if _is_placeholder(merged.get('channel_id')) and custom_config.get('channel_id'):
            merged['channel_id'] = str(custom_config['channel_id']).strip()
    if tool_name in ('send_channel_message', 'send_dm'):
        if _is_placeholder(merged.get('content')) and custom_config.get('content'):
            merged['content'] = str(custom_config['content'])
    if tool_name in ('get_members_by_role', 'assign_role', 'remove_role', 'create_role', 'delete_role'):
        if _is_placeholder(merged.get('role_name')) and custom_config.get('role_name'):
            merged['role_name'] = str(custom_config['role_name']).strip()
    if tool_name in (
        'get_member_by_id',
        'assign_role',
        'remove_role',
        'kick_member',
        'ban_member',
        'timeout_member',
        'unban_member',
        'set_nickname',
        'send_dm',
        'create_text_channel',
    ):
        if _is_placeholder(merged.get('user_id')) and custom_config.get('user_id'):
            merged['user_id'] = str(custom_config['user_id']).strip()
    if tool_name in ('create_text_channel', 'create_voice_channel'):
        if _is_placeholder(merged.get('channel_name')) and custom_config.get('channel_name'):
            merged['channel_name'] = str(custom_config['channel_name']).strip()
        if _is_placeholder(merged.get('category_name')) and custom_config.get('category_name'):
            merged['category_name'] = str(custom_config['category_name']).strip()
        if _is_placeholder(merged.get('topic')) and custom_config.get('topic'):
            merged['topic'] = str(custom_config['topic']).strip()
    if tool_name == 'create_category':
        if _is_placeholder(merged.get('category_name')) and custom_config.get('category_name'):
            merged['category_name'] = str(custom_config['category_name']).strip()
    if tool_name == 'create_thread':
        if _is_placeholder(merged.get('thread_name')) and custom_config.get('thread_name'):
            merged['thread_name'] = str(custom_config['thread_name']).strip()
    if tool_name == 'rename_channel':
        if _is_placeholder(merged.get('new_name')) and custom_config.get('new_name'):
            merged['new_name'] = str(custom_config['new_name']).strip()
    if tool_name == 'set_nickname':
        if _is_placeholder(merged.get('nickname')) and custom_config.get('nickname'):
            merged['nickname'] = str(custom_config['nickname']).strip()
    if tool_name == 'create_role':
        if _is_placeholder(merged.get('color')) and custom_config.get('color'):
            merged['color'] = str(custom_config['color']).strip()
    if tool_name in ('kick_member', 'ban_member', 'timeout_member', 'unban_member', 'delete_channel', 'delete_role'):
        if _is_placeholder(merged.get('reason')) and custom_config.get('reason'):
            merged['reason'] = str(custom_config['reason']).strip()
    if tool_name == 'purge_messages' and not merged.get('limit') and custom_config.get('limit') is not None:
        merged['limit'] = custom_config['limit']
    if tool_name == 'timeout_member' and not merged.get('minutes') and custom_config.get('minutes') is not None:
        merged['minutes'] = custom_config['minutes']
    return merged


async def _fetch_guild_members(guild: Any, limit: int = 100) -> list[Any]:
    cached = list(getattr(guild, 'members', []) or [])
    if len(cached) > 1 or not hasattr(guild, 'fetch_members'):
        return cached[:limit]
    members = []
    async for member in guild.fetch_members(limit=limit):
        members.append(member)
    return members


async def _resolve_member_by_id(guild: Any, raw_id: str) -> Optional[Any]:
    text = str(raw_id).strip()
    if not text.isdigit():
        return None
    uid = int(text)
    member = guild.get_member(uid) if hasattr(guild, 'get_member') else None
    if member is None and hasattr(guild, 'fetch_member'):
        try:
            member = await guild.fetch_member(uid)
        except discord.NotFound:
            return None
    return member


async def _resolve_target_members(
    guild: Any,
    args: dict[str, Any],
    ctx: dict[str, Any],
) -> list[Any]:
    raw_uid = str(args.get('user_id') or '').strip()
    if raw_uid and not _is_placeholder(raw_uid):
        member = await _resolve_member_by_id(guild, raw_uid)
        if member is None:
            raise ValueError(f'대상 멤버(ID: {raw_uid})를 서버에서 찾을 수 없습니다.')
        return [member]
    return list(ctx.get('members') or [])


def _has_no_target(
    steps: list[dict[str, Any]],
    tool_name: str,
    config: dict[str, Any],
    ctx: dict[str, Any],
) -> bool:
    """승인 단계 뒤의 위험 Tool이 대상 없이 실행될 상황인지 본다."""
    step = next((s for s in steps if s.get('tool') == tool_name), None)
    if tool_name not in DESTRUCTIVE_TOOLS or step is None or ctx['members']:
        return False
    return _is_placeholder(_merge_custom_config(tool_name, step.get('args') or {}, config).get('user_id'))


async def _resolve_text_channel(guild: Any, current_channel: Any, args: dict[str, Any]) -> Any:
    raw_cid = str(args.get('channel_id') or '').strip()
    if raw_cid and raw_cid.isdigit():
        cid = int(raw_cid)
        ch = guild.get_channel(cid) if hasattr(guild, 'get_channel') else None
        if ch is None and hasattr(guild, 'fetch_channel'):
            ch = await guild.fetch_channel(cid)
        if ch is not None:
            return ch
    if current_channel is not None:
        return current_channel
    system_ch = getattr(guild, 'system_channel', None)
    if system_ch is not None:
        return system_ch
    for ch in getattr(guild, 'text_channels', []) or []:
        return ch
    raise ValueError('메시지를 보낼 수 있는 텍스트 채널을 찾을 수 없습니다.')


def _find_role(guild: Any, role_name: str) -> Any:
    target = (role_name or '').strip().lower()
    if not target:
        return None
    for role in getattr(guild, 'roles', []) or []:
        if role.name.lower() == target:
            return role
    return None


def _find_category(guild: Any, category_name: str) -> Any:
    target = (category_name or '').strip().lower()
    if not target:
        return None
    for cat in getattr(guild, 'categories', []) or []:
        if cat.name.lower() == target:
            return cat
    return None


def _parse_hex_color(raw: Any) -> Optional[discord.Color]:
    text = str(raw or '').strip().lstrip('#')
    if not re.match(r'^[0-9a-fA-F]{6}$', text):
        return None
    return discord.Color(int(text, 16))


async def _resolve_any_channel(guild: Any, current_channel: Any, args: dict[str, Any]) -> Any:
    raw_cid = str(args.get('channel_id') or '').strip()
    if raw_cid and raw_cid.isdigit():
        cid = int(raw_cid)
        ch = guild.get_channel(cid) if hasattr(guild, 'get_channel') else None
        if ch is None and hasattr(guild, 'fetch_channel'):
            ch = await guild.fetch_channel(cid)
        if ch is not None:
            return ch
    if current_channel is not None:
        return current_channel
    raise ValueError('대상 채널을 찾을 수 없습니다.')


def _build_ctx_summary(ctx: dict[str, Any]) -> str:
    parts: list[str] = []
    members = ctx.get('members') or []
    roles = ctx.get('roles') or []
    channels = ctx.get('channels') or []
    server_info = ctx.get('server_info') or ''
    if server_info:
        parts.append(server_info)
    if members:
        names = ', '.join(getattr(m, 'display_name', str(m)) for m in members[:15])
        suffix = f' 외 {len(members) - 15}명' if len(members) > 15 else ''
        parts.append(f'조회된 멤버 {len(members)}명: {names}{suffix}')
    if roles:
        rnames = ', '.join(getattr(r, 'name', str(r)) for r in roles[:20])
        parts.append(f'역할 {len(roles)}개: {rnames}')
    if channels:
        cnames = ', '.join(getattr(c, 'name', str(c)) for c in channels[:20])
        suffix = f' 외 {len(channels) - 20}개' if len(channels) > 20 else ''
        parts.append(f'채널 {len(channels)}개: {cnames}{suffix}')
    return '\n'.join(parts) or '실행 결과가 없습니다.'


def _parse_date(date_str: str) -> datetime:
    """YYYY-MM-DD 날짜를 KST 자정(00:00:00+09:00)으로 변환합니다."""
    dt = datetime.strptime(date_str.strip(), '%Y-%m-%d')
    return dt.replace(tzinfo=KST)


async def execute_skill_steps(
    guild: Any,
    channel: Any,
    steps: list[dict[str, Any]],
    custom_config: Optional[dict[str, Any]] = None,
    approval_callback: Optional[ApprovalCallback] = None,
) -> SkillExecutionResult:
    """선언형 steps를 순서대로 실행하고 단계별 결과와 요약을 반환한다."""
    if guild is None:
        return SkillExecutionResult(
            status='failed',
            summary='실행할 Discord 서버(Guild)를 찾을 수 없습니다.',
        )

    config = custom_config or {}
    sorted_steps = sorted(steps or [], key=lambda s: s.get('order', 0))
    # members가 None이면 조회 전, []이면 조회했지만 0명 (0명을 서버 전체로 바꾸면 안 된다)
    ctx: dict[str, Any] = {'members': None, 'roles': [], 'channels': [], 'server_info': ''}
    step_results: list[dict[str, Any]] = []
    requires_approval = False

    for idx, step in enumerate(sorted_steps, start=1):
        tool_name = step.get('tool', '')
        args = _merge_custom_config(tool_name, step.get('args') or {}, config)
        order = step.get('order', idx)

        try:
            if tool_name == 'get_members':
                limit = int(args.get('limit') or 50)
                members = await _fetch_guild_members(guild, limit=max(1, min(limit, 500)))
                ctx['members'] = members
                detail = f'멤버 {len(members)}명 조회'

            elif tool_name == 'get_member_by_id':
                uid = str(args.get('user_id') or '').strip()
                member = await _resolve_member_by_id(guild, uid)
                if member is None:
                    raise ValueError(f'멤버(ID: {uid})를 찾을 수 없습니다.')
                ctx['members'] = [member]
                detail = f'멤버 조회 완료: {member.display_name}'

            elif tool_name == 'get_roles':
                roles = [r for r in (getattr(guild, 'roles', []) or []) if r.name != '@everyone']
                ctx['roles'] = roles
                detail = f'역할 {len(roles)}개 조회'

            elif tool_name == 'get_members_by_role':
                role_name = str(args.get('role_name') or '').strip()
                role = _find_role(guild, role_name)
                if role is None:
                    raise ValueError(f'서버에서 "{role_name}" 역할을 찾을 수 없습니다.')
                members = list(getattr(role, 'members', []) or [])
                if not members:
                    all_members = await _fetch_guild_members(guild, limit=250)
                    members = [m for m in all_members if role in getattr(m, 'roles', [])]
                ctx['members'] = members
                detail = f'"{role.name}" 역할 멤버 {len(members)}명 조회'

            elif tool_name == 'filter_members_by_join_date':
                source_members = ctx['members']
                if source_members is None:
                    source_members = await _fetch_guild_members(guild, limit=250)
                before_dt = _parse_date(args['before']) if args.get('before') else None
                after_dt = _parse_date(args['after']) if args.get('after') else None
                filtered = []
                for m in source_members:
                    joined = getattr(m, 'joined_at', None)
                    if joined is None:
                        continue
                    if joined.tzinfo is None:
                        joined = joined.replace(tzinfo=timezone.utc)
                    joined_kst = joined.astimezone(KST)
                    if before_dt and joined_kst >= before_dt:
                        continue
                    if after_dt and joined_kst < after_dt:
                        continue
                    filtered.append(m)
                ctx['members'] = filtered
                detail = f'가입일 조건 일치 멤버 {len(filtered)}명 필터링'

            elif tool_name == 'send_channel_message':
                target_ch = await _resolve_text_channel(guild, channel, args)
                content = str(args.get('content') or '').strip()
                if content == '입력메시지':
                    content = ''
                if args.get('summary') or not content:
                    summary_body = _build_ctx_summary(ctx)
                    content = f'{content}\n{summary_body}'.strip() if content else summary_body
                await target_ch.send(content[:2000])
                detail = f'#{getattr(target_ch, "name", target_ch)} 채널에 메시지 전송'

            elif tool_name == 'request_user_approval':
                requires_approval = True
                action = str(args.get('action') or 'high_risk_action')
                no_target = _has_no_target(sorted_steps[idx:], action, config, ctx)
                if approval_callback is not None and not no_target:
                    approved = await approval_callback(action, ctx)
                    if not approved:
                        step_results.append({
                            'order': order,
                            'tool': tool_name,
                            'status': 'cancelled',
                            'detail': f'{action} 실행이 승인되지 않았습니다.',
                        })
                        return SkillExecutionResult(
                            status='cancelled',
                            requires_approval=True,
                            summary=f'고위험 작업({action}) 승인이 취소되었거나 시간 초과되어 중단했습니다.',
                            step_results=step_results,
                        )
                detail = '대상 멤버가 없어 승인 요청 생략' if no_target else f'{action} 실행 승인 완료'

            elif tool_name == 'assign_role':
                role_name = str(args.get('role_name') or '').strip()
                role = _find_role(guild, role_name)
                if role is None:
                    raise ValueError(f'부여할 "{role_name}" 역할을 찾을 수 없습니다.')
                targets = await _resolve_target_members(guild, args, ctx)
                for member in targets:
                    await member.add_roles(role, reason='SkillCord 자동 역할 부여')
                detail = f'{len(targets)}명에게 "{role.name}" 역할 부여'

            elif tool_name == 'remove_role':
                role_name = str(args.get('role_name') or '').strip()
                role = _find_role(guild, role_name)
                if role is None:
                    raise ValueError(f'제거할 "{role_name}" 역할을 찾을 수 없습니다.')
                targets = await _resolve_target_members(guild, args, ctx)
                for member in targets:
                    await member.remove_roles(role, reason='SkillCord 자동 역할 제거')
                detail = (
                    f'{len(targets)}명에게서 "{role.name}" 역할 제거' if targets
                    else '대상 멤버가 없어 역할을 제거하지 않았습니다'
                )

            elif tool_name == 'kick_member':
                reason = str(args.get('reason') or 'SkillCord Skill 실행').strip()
                targets = await _resolve_target_members(guild, args, ctx)
                if len(targets) > MAX_DESTRUCTIVE_TARGETS:
                    raise ValueError(f'안전 제한 초과: 한 번에 최대 {MAX_DESTRUCTIVE_TARGETS}명까지만 강퇴할 수 있습니다.')
                for member in targets:
                    await member.kick(reason=reason)
                detail = f'멤버 {len(targets)}명 강퇴 완료' if targets else '대상 멤버가 없어 강퇴하지 않았습니다'

            elif tool_name == 'ban_member':
                reason = str(args.get('reason') or 'SkillCord Skill 실행').strip()
                targets = await _resolve_target_members(guild, args, ctx)
                if len(targets) > MAX_DESTRUCTIVE_TARGETS:
                    raise ValueError(f'안전 제한 초과: 한 번에 최대 {MAX_DESTRUCTIVE_TARGETS}명까지만 차단할 수 있습니다.')
                for member in targets:
                    await member.ban(reason=reason)
                detail = f'멤버 {len(targets)}명 차단 완료' if targets else '대상 멤버가 없어 차단하지 않았습니다'

            elif tool_name == 'get_channels':
                ctype = str(args.get('channel_type') or 'all').strip().lower()
                if ctype == 'text':
                    channels = list(getattr(guild, 'text_channels', []) or [])
                elif ctype == 'voice':
                    channels = list(getattr(guild, 'voice_channels', []) or [])
                elif ctype == 'category':
                    channels = list(getattr(guild, 'categories', []) or [])
                else:
                    channels = list(getattr(guild, 'channels', []) or [])
                ctx['channels'] = channels
                detail = f'채널 {len(channels)}개 조회 ({ctype})'

            elif tool_name == 'get_server_info':
                gname = getattr(guild, 'name', '서버')
                mcount = getattr(guild, 'member_count', None)
                if mcount is None:
                    mcount = len(getattr(guild, 'members', []) or [])
                ccount = len(getattr(guild, 'channels', []) or [])
                rcount = len([r for r in (getattr(guild, 'roles', []) or []) if r.name != '@everyone'])
                boost = getattr(guild, 'premium_tier', 0)
                info = f'서버 "{gname}" · 멤버 {mcount}명 · 채널 {ccount}개 · 역할 {rcount}개 · 부스트 Lv.{boost}'
                ctx['server_info'] = info
                detail = info

            elif tool_name == 'create_text_channel':
                ch_name = str(args.get('channel_name') or '').strip()
                if not ch_name:
                    raise ValueError('생성할 channel_name이 비어 있습니다.')
                category = _find_category(guild, str(args.get('category_name') or ''))
                topic = str(args.get('topic') or '').strip() or None
                is_private = bool(args.get('private', False))
                kwargs: dict[str, Any] = {'name': ch_name[:100]}
                if category is not None:
                    kwargs['category'] = category
                if topic:
                    kwargs['topic'] = topic[:1024]
                if is_private:
                    overwrites: dict[Any, Any] = {
                        guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    }
                    bot_member = getattr(guild, 'me', None)
                    if bot_member is not None:
                        overwrites[bot_member] = discord.PermissionOverwrite(
                            view_channel=True,
                            send_messages=True,
                            read_message_history=True,
                        )
                    targets = await _resolve_target_members(guild, args, ctx)
                    for target_member in targets[:10]:
                        overwrites[target_member] = discord.PermissionOverwrite(
                            view_channel=True,
                            send_messages=True,
                            read_message_history=True,
                        )
                    kwargs['overwrites'] = overwrites
                created = await guild.create_text_channel(**kwargs)
                ctx['channels'] = [created]
                detail = (
                    f'비공개 텍스트 채널 "#{created.name}" 생성'
                    if is_private
                    else f'텍스트 채널 "#{created.name}" 생성'
                )

            elif tool_name == 'create_voice_channel':
                ch_name = str(args.get('channel_name') or '').strip()
                if not ch_name:
                    raise ValueError('생성할 channel_name이 비어 있습니다.')
                category = _find_category(guild, str(args.get('category_name') or ''))
                user_limit = max(0, min(int(args.get('user_limit') or 0), 99))
                kwargs = {'name': ch_name[:100], 'user_limit': user_limit}
                if category is not None:
                    kwargs['category'] = category
                created = await guild.create_voice_channel(**kwargs)
                ctx['channels'] = [created]
                detail = f'음성 채널 "{created.name}" 생성'

            elif tool_name == 'create_category':
                cat_name = str(args.get('category_name') or '').strip()
                if not cat_name:
                    raise ValueError('생성할 category_name이 비어 있습니다.')
                created = await guild.create_category(name=cat_name[:100])
                ctx['channels'] = [created]
                detail = f'카테고리 "{created.name}" 생성'

            elif tool_name == 'rename_channel':
                new_name = str(args.get('new_name') or '').strip()
                if not new_name:
                    raise ValueError('변경할 new_name이 비어 있습니다.')
                target_ch = await _resolve_any_channel(guild, channel, args)
                old_name = getattr(target_ch, 'name', str(target_ch))
                await target_ch.edit(name=new_name[:100], reason='SkillCord 채널 이름 변경')
                detail = f'채널 이름 변경: "{old_name}" → "{new_name[:100]}"'

            elif tool_name == 'delete_channel':
                raw_cid = str(args.get('channel_id') or '').strip()
                if not raw_cid.isdigit():
                    raise ValueError('삭제할 channel_id는 숫자 ID여야 합니다.')
                target_ch = guild.get_channel(int(raw_cid)) if hasattr(guild, 'get_channel') else None
                if target_ch is None and hasattr(guild, 'fetch_channel'):
                    target_ch = await guild.fetch_channel(int(raw_cid))
                if target_ch is None:
                    raise ValueError(f'채널(ID: {raw_cid})을 찾을 수 없습니다.')
                cname = getattr(target_ch, 'name', raw_cid)
                reason = str(args.get('reason') or 'SkillCord 채널 삭제').strip()
                await target_ch.delete(reason=reason)
                detail = f'채널 "{cname}" 삭제 완료'

            elif tool_name == 'create_thread':
                thread_name = str(args.get('thread_name') or '').strip()
                if not thread_name:
                    raise ValueError('생성할 thread_name이 비어 있습니다.')
                target_ch = await _resolve_text_channel(guild, channel, args)
                is_private = bool(args.get('private', False))
                thread_type = (
                    discord.ChannelType.private_thread
                    if is_private
                    else discord.ChannelType.public_thread
                )
                thread = await target_ch.create_thread(
                    name=thread_name[:100],
                    type=thread_type,
                    reason='SkillCord 스레드 생성',
                )
                detail = f'스레드 "{thread.name}" 생성'

            elif tool_name == 'create_role':
                role_name = str(args.get('role_name') or '').strip()
                if not role_name:
                    raise ValueError('생성할 role_name이 비어 있습니다.')
                color = _parse_hex_color(args.get('color'))
                role_kwargs: dict[str, Any] = {
                    'name': role_name[:100],
                    'mentionable': bool(args.get('mentionable', False)),
                    'hoist': bool(args.get('hoist', False)),
                    'reason': 'SkillCord 역할 생성',
                }
                if color is not None:
                    role_kwargs['colour'] = color
                role = await guild.create_role(**role_kwargs)
                ctx['roles'] = [role]
                detail = f'역할 "{role.name}" 생성 완료'

            elif tool_name == 'delete_role':
                role_name = str(args.get('role_name') or '').strip()
                role = _find_role(guild, role_name)
                if role is None:
                    raise ValueError(f'삭제할 "{role_name}" 역할을 찾을 수 없습니다.')
                reason = str(args.get('reason') or 'SkillCord 역할 삭제').strip()
                await role.delete(reason=reason)
                detail = f'역할 "{role.name}" 삭제 완료'

            elif tool_name == 'set_nickname':
                nickname = str(args.get('nickname') or '').strip()[:32] or None
                targets = await _resolve_target_members(guild, args, ctx)
                for member in targets:
                    await member.edit(nick=nickname, reason='SkillCord 별명 변경')
                detail = (
                    f'{len(targets)}명 별명 변경 → "{nickname or "기본값"}"'
                    if targets
                    else '대상 멤버가 없어 별명을 변경하지 않았습니다'
                )

            elif tool_name == 'send_dm':
                targets = await _resolve_target_members(guild, args, ctx)
                if len(targets) > MAX_DM_TARGETS:
                    raise ValueError(f'안전 제한 초과: 한 번에 최대 {MAX_DM_TARGETS}명까지만 DM을 보낼 수 있습니다.')
                content = str(args.get('content') or '').strip()
                if content == '입력메시지':
                    content = ''
                if args.get('summary') or not content:
                    summary_body = _build_ctx_summary(ctx)
                    content = f'{content}\n{summary_body}'.strip() if content else summary_body
                sent = 0
                for member in targets:
                    await member.send(content[:2000])
                    sent += 1
                detail = f'{sent}명에게 DM 전송 완료' if sent else '대상 멤버가 없어 DM을 보내지 않았습니다'

            elif tool_name == 'pin_message':
                target_ch = await _resolve_text_channel(guild, channel, args)
                raw_mid = str(args.get('message_id') or '').strip()
                msg = None
                if raw_mid and raw_mid.isdigit():
                    msg = await target_ch.fetch_message(int(raw_mid))
                else:
                    async for m in target_ch.history(limit=1):
                        msg = m
                        break
                if msg is None:
                    raise ValueError('고정할 메시지를 찾을 수 없습니다.')
                await msg.pin(reason='SkillCord 메시지 고정')
                detail = f'#{getattr(target_ch, "name", target_ch)} 채널 메시지 고정 완료'

            elif tool_name == 'purge_messages':
                limit = max(1, min(int(args.get('limit') or 1), MAX_PURGE_LIMIT))
                target_ch = await _resolve_text_channel(guild, channel, args)
                deleted = await target_ch.purge(limit=limit)
                detail = f'#{getattr(target_ch, "name", target_ch)} 채널 메시지 {len(deleted)}개 삭제 완료'

            elif tool_name == 'timeout_member':
                minutes = max(1, min(int(args.get('minutes') or 1), MAX_TIMEOUT_MINUTES))
                reason = str(args.get('reason') or 'SkillCord 타임아웃').strip()
                targets = await _resolve_target_members(guild, args, ctx)
                if len(targets) > MAX_DESTRUCTIVE_TARGETS:
                    raise ValueError(f'안전 제한 초과: 한 번에 최대 {MAX_DESTRUCTIVE_TARGETS}명까지만 타임아웃할 수 있습니다.')
                until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
                for member in targets:
                    await member.timeout(until, reason=reason)
                detail = (
                    f'멤버 {len(targets)}명 {minutes}분 타임아웃 완료'
                    if targets
                    else '대상 멤버가 없어 타임아웃하지 않았습니다'
                )

            elif tool_name == 'unban_member':
                raw_uid = str(args.get('user_id') or '').strip()
                if not raw_uid.isdigit():
                    raise ValueError('차단 해제할 user_id는 숫자 ID여야 합니다.')
                reason = str(args.get('reason') or 'SkillCord 차단 해제').strip()
                await guild.unban(discord.Object(id=int(raw_uid)), reason=reason)
                detail = f'멤버(ID: {raw_uid}) 차단 해제 완료'

            else:
                raise ValueError(f'허용되지 않은 Tool입니다: {tool_name}')

            step_results.append({
                'order': order,
                'tool': tool_name,
                'status': 'success',
                'detail': detail,
            })

        except discord.Forbidden as exc:
            err_msg = f'Discord 권한 부족 ({tool_name}): 봇 역할 위치나 서버 권한을 확인해 주세요. ({exc})'
            step_results.append({'order': order, 'tool': tool_name, 'status': 'failed', 'detail': err_msg})
            return SkillExecutionResult(
                status='failed',
                requires_approval=requires_approval,
                summary=err_msg,
                step_results=step_results,
            )
        except Exception as exc:
            err_msg = f'{order}단계({tool_name}) 실패: {exc}'
            step_results.append({'order': order, 'tool': tool_name, 'status': 'failed', 'detail': err_msg})
            return SkillExecutionResult(
                status='failed',
                requires_approval=requires_approval,
                summary=err_msg,
                step_results=step_results,
            )

    summary = ' → '.join(item['detail'] for item in step_results) or '실행 완료'
    return SkillExecutionResult(
        status='success',
        requires_approval=requires_approval,
        summary=summary,
        step_results=step_results,
    )
