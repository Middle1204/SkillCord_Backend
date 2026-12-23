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
PLACEHOLDER_VALUES = {'', '대상역할', '대상멤버ID', '대상채널ID'}
MAX_DESTRUCTIVE_TARGETS = 25
# 멤버를 대상으로 하는 위험 Tool. 대상이 0명이면 승인을 요청하지 않는다
DESTRUCTIVE_TOOLS = {'kick_member', 'ban_member', 'remove_role'}

ApprovalCallback = Callable[[str, dict[str, Any]], Awaitable[bool]]


@dataclass
class SkillExecutionResult:
    status: str  # 'success' | 'failed' | 'cancelled'
    requires_approval: bool = False
    summary: str = ''
    step_results: list[dict[str, Any]] = field(default_factory=list)


def sanitize_command_name(raw_name: str, fallback_id: Optional[int] = None) -> str:
    """Discord 슬래시/접두어 명령 이름 규칙([a-z0-9_-]{1,32})에 맞게 정규화한다."""
    cleaned = re.sub(r'[^a-z0-9_-]+', '_', (raw_name or '').strip().lower()).strip('_-')
    if not cleaned:
        return f'skill_{fallback_id}' if fallback_id else 'skill'
    return cleaned[:32]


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

    if tool_name == 'send_channel_message':
        if _is_placeholder(merged.get('channel_id')) and custom_config.get('channel_id'):
            merged['channel_id'] = str(custom_config['channel_id']).strip()
        if not merged.get('content') and custom_config.get('content'):
            merged['content'] = str(custom_config['content'])
    if tool_name in ('get_members_by_role', 'assign_role', 'remove_role'):
        if _is_placeholder(merged.get('role_name')) and custom_config.get('role_name'):
            merged['role_name'] = str(custom_config['role_name']).strip()
    if tool_name in ('get_member_by_id', 'assign_role', 'remove_role', 'kick_member', 'ban_member'):
        if _is_placeholder(merged.get('user_id')) and custom_config.get('user_id'):
            merged['user_id'] = str(custom_config['user_id']).strip()
    if tool_name in ('kick_member', 'ban_member'):
        if not merged.get('reason') and custom_config.get('reason'):
            merged['reason'] = str(custom_config['reason']).strip()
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


def _build_ctx_summary(ctx: dict[str, Any]) -> str:
    parts: list[str] = []
    members = ctx.get('members') or []
    roles = ctx.get('roles') or []
    if members:
        names = ', '.join(getattr(m, 'display_name', str(m)) for m in members[:15])
        suffix = f' 외 {len(members) - 15}명' if len(members) > 15 else ''
        parts.append(f'조회된 멤버 {len(members)}명: {names}{suffix}')
    if roles:
        rnames = ', '.join(getattr(r, 'name', str(r)) for r in roles[:20])
        parts.append(f'역할 {len(roles)}개: {rnames}')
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
    ctx: dict[str, Any] = {'members': None, 'roles': []}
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
