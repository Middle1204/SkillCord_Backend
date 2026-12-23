"""
Django 백엔드 내부에서 사용자별 Discord 봇을 구동·동기화·실행하는 멀티-봇 런타임 매니저.
- 슬래시 커맨드(/skills, /run, /create_skill + 장착 Skill 동적 슬래시 커맨드)
- @봇 멘션 자연어 처리 & !명령어 접두어 실행 (Message Content Intent 활성화 시)
- 웹 패널에서 봇 시작/중지/동기화 및 실제 Discord 서버 실행 제어
"""

from __future__ import annotations

import asyncio
import atexit
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

import discord
from asgiref.sync import sync_to_async
from discord import app_commands
from django.db import close_old_connections
from django.db.models import F
from django.utils import timezone

from agents.models import AgentGenerationLog
from agents.views import _find_similar_skills, select_approved_tools
from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.skill_generator import SkillGenerationError, generate_skill
from ai_engine.skill_validator import check_skill_for_publish, validate_skill
from ai_engine.tool_planner import plan_tools_for_request
from skills.models import Category, Skill

from .crypto import decrypt_bot_token
from .executor import SkillExecutionResult, execute_skill_steps, infer_slash_params, sanitize_command_name
from .models import Bot, BotExecutionLog, BotInstalledSkill

logger = logging.getLogger(__name__)

RESERVED_COMMANDS = {'skills', 'run', 'create_skill', 'rename_command'}
PRIVILEGED_START_TIMEOUT_SEC = 10.0
BASIC_START_TIMEOUT_SEC = 12.0
INTENT_PORTAL_GUIDE = (
    'Discord Developer Portal(discord.com/developers/applications) → 내 애플리케이션 → '
    '왼쪽 "봇(Bot)" 메뉴 → 아래쪽 "Privileged Gateway Intents"에서 '
    'SERVER MEMBERS INTENT와 MESSAGE CONTENT INTENT를 켜고 "변경 사항 저장"을 눌러 주세요.'
)


def _is_authorized_actor(owner_discord_id: str, user: Any, guild: Any) -> bool:
    """Discord 서버 관리자(Administrator/Manage Guild) 또는 등록된 봇 소유자인지 확인한다."""
    if owner_discord_id and str(getattr(user, 'id', '')) == owner_discord_id.strip():
        return True
    if guild is not None and getattr(guild, 'owner_id', None) == getattr(user, 'id', None):
        return True
    perms = getattr(user, 'guild_permissions', None)
    if perms is not None and (perms.administrator or perms.manage_guild):
        return True
    return False


# ---------------------------------------------------------------------------
# Synchronous DB helpers (always run via sync_to_async + close_old_connections)
# ---------------------------------------------------------------------------

def _db_get_bot_start_info(bot_id: int) -> dict[str, Any]:
    close_old_connections()
    bot = Bot.objects.select_related('owner').get(pk=bot_id)
    token = decrypt_bot_token(bot.encrypted_bot_token) if bot.encrypted_bot_token else ''
    return {
        'id': bot.id,
        'owner_id': bot.owner_id,
        'owner_username': bot.owner.username,
        'name': bot.name,
        'guild_id': (bot.guild_id or '').strip(),
        'owner_discord_id': (bot.owner_discord_id or '').strip(),
        'token': token,
    }


def _db_update_bot_state(
    bot_id: int,
    *,
    connection_status: str,
    discord_user_id: Optional[str] = None,
    discord_username: Optional[str] = None,
    last_error: str = '',
) -> None:
    close_old_connections()
    fields: dict[str, Any] = {
        'connection_status': connection_status,
        'last_error': last_error,
        'updated_at': timezone.now(),
    }
    if discord_user_id is not None:
        fields['discord_user_id'] = discord_user_id
    if discord_username is not None:
        fields['discord_username'] = discord_username
    Bot.objects.filter(pk=bot_id).update(**fields)


def _db_get_enabled_installations(bot_id: int) -> list[dict[str, Any]]:
    close_old_connections()
    rows = (
        BotInstalledSkill.objects.filter(
            bot_id=bot_id,
            is_enabled=True,
            skill__status=Skill.STATUS_ACTIVE,
            skill__is_executable=True,
        )
        .select_related('skill')
        .order_by('id')
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        cmd = sanitize_command_name(row.command_name or row.skill.name, fallback_id=row.skill_id)
        items.append({
            'installation_id': row.id,
            'skill_id': row.skill_id,
            'skill_name': row.skill.name,
            'description': (row.skill.description or row.skill.name).split('\n')[0][:95] or row.skill.name,
            'command_name': cmd,
            'steps': row.skill.steps,
            'risk_level': row.skill.risk_level,
            'custom_config': row.custom_config or {},
        })
    return items


def _db_get_installation_for_exec(bot_id: int, installation_id: int) -> Optional[dict[str, Any]]:
    close_old_connections()
    row = (
        BotInstalledSkill.objects.filter(
            pk=installation_id,
            bot_id=bot_id,
            skill__status=Skill.STATUS_ACTIVE,
        )
        .select_related('skill', 'bot')
        .first()
    )
    if not row:
        return None
    return {
        'installation_id': row.id,
        'skill_id': row.skill_id,
        'skill_name': row.skill.name,
        'steps': row.skill.steps,
        'risk_level': row.skill.risk_level,
        'is_executable': row.skill.is_executable,
        'custom_config': row.custom_config or {},
        'owner_discord_id': (row.bot.owner_discord_id or '').strip(),
    }


def _db_record_execution_log(
    bot_id: int,
    *,
    skill_id: Optional[int],
    skill_name: str,
    trigger_source: str,
    guild_id: str,
    channel_id: str,
    actor_name: str,
    actor_discord_id: str,
    result: SkillExecutionResult,
) -> int:
    close_old_connections()
    log = BotExecutionLog.objects.create(
        bot_id=bot_id,
        skill_id=skill_id,
        skill_name=skill_name[:100],
        trigger_source=trigger_source,
        guild_id=str(guild_id or '')[:30],
        channel_id=str(channel_id or '')[:30],
        actor_name=str(actor_name or '')[:100],
        actor_discord_id=str(actor_discord_id or '')[:30],
        status=result.status,
        requires_approval=result.requires_approval,
        summary=result.summary,
        step_results=result.step_results,
    )
    return log.id


def _db_plan_skill_tools(prompt: str) -> dict[str, Any]:
    """LLM 호출 전에 요청에 맞는 Tool 탐색과 역할 요약을 계산한다."""
    close_old_connections()
    plan = plan_tools_for_request(prompt, ALLOWED_TOOLS)
    similar_skills = _find_similar_skills(prompt)
    return {
        **plan,
        'similar_skills': similar_skills[:3],
    }


def _db_generate_skill_draft(
    bot_id: int,
    prompt: str,
    approved_tools: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Discord 명령에서 ai_engine으로 Skill 초안 생성 + 로그 저장."""
    from django.conf import settings

    close_old_connections()
    bot = Bot.objects.select_related('owner').get(pk=bot_id)
    similar_skills = _find_similar_skills(prompt)
    selected_tools = select_approved_tools(approved_tools)
    try:
        draft = generate_skill(
            user_prompt=prompt,
            allowed_tools=selected_tools,
            api_key=settings.OPENAI_API_KEY or settings.GMS_KEY,
            base_url=settings.OPENAI_BASE_URL or None,
            similar_skills=similar_skills,
        )
        validation = validate_skill(draft)
        if not validation.is_valid:
            AgentGenerationLog.objects.create(
                user=bot.owner,
                prompt=prompt,
                status=AgentGenerationLog.STATUS_FAILED,
                token_usage=draft.get('token_usage', 0),
                error_code='VALIDATION_FAILED',
                error_message='; '.join(validation.errors),
            )
            return {'ok': False, 'error': '; '.join(validation.errors)}

        AgentGenerationLog.objects.create(
            user=bot.owner,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_SUCCESS,
            token_usage=draft.get('token_usage', 0),
            tool_sequence=validation.required_tools,
        )
        return {
            'ok': True,
            'similar_skills': similar_skills[:3],
            'draft': {
                **draft,
                'name': (draft.get('name') or 'generated_skill')[:100],
                'description': draft.get('description') or prompt,
                'required_tools': validation.required_tools,
                'risk_level': validation.risk_level,
                'requires_approval': validation.requires_approval,
                'is_executable': validation.is_executable,
            },
        }
    except SkillGenerationError as exc:
        AgentGenerationLog.objects.create(
            user=bot.owner,
            prompt=prompt,
            status=AgentGenerationLog.STATUS_FAILED,
            token_usage=exc.token_usage,
            error_code=exc.code,
            error_message=exc.message,
        )
        return {'ok': False, 'error': f'[{exc.code}] {exc.message}'}


def _db_save_and_optionally_install_skill(
    bot_id: int,
    draft: dict[str, Any],
    *,
    install_to_bot: bool,
) -> dict[str, Any]:
    close_old_connections()
    bot = Bot.objects.select_related('owner').get(pk=bot_id)
    category = (
        Category.objects.filter(slug=draft.get('category_slug')).first()
        or Category.objects.first()
    )
    if category is None:
        category = Category.objects.create(name='유틸리티', slug='utility')

    steps = draft['steps']
    required_tools = draft.get('required_tools', [])
    risk_level = draft.get('risk_level', Skill.RISK_LOW)
    is_executable = bool(draft.get('is_executable', True))
    is_public = not install_to_bot

    if is_public:
        pub = check_skill_for_publish(
            {'steps': steps, 'required_tools': required_tools, 'risk_level': risk_level}
        )
        if not pub['ok']:
            raise ValueError('; '.join(e['message'] for e in pub['errors']))
        fixed = pub['fixed_skill']
        steps = fixed['steps']
        required_tools = fixed['required_tools']
        risk_level = fixed['risk_level']
        is_executable = fixed['is_executable']

    skill = Skill.objects.create(
        author=bot.owner,
        category=category,
        name=draft['name'][:100],
        description=draft['description'],
        tags=draft.get('tags', []) if isinstance(draft.get('tags'), list) else [],
        steps=steps,
        required_tools=required_tools,
        risk_level=risk_level,
        source_type=Skill.SOURCE_AI,
        is_executable=is_executable,
        is_public=is_public,
    )

    cmd_name = sanitize_command_name(skill.name, fallback_id=skill.id)
    installed = False
    if install_to_bot:
        _, created = BotInstalledSkill.objects.get_or_create(
            bot=bot,
            skill=skill,
            defaults={'command_name': cmd_name, 'is_enabled': True},
        )
        if created:
            Skill.objects.filter(pk=skill.pk).update(use_count=F('use_count') + 1)
        installed = True

    return {'skill_id': skill.id, 'skill_name': skill.name, 'command_name': cmd_name, 'installed': installed}


def _db_rename_installed_command(bot_id: int, current_name: str, new_name: str) -> dict[str, Any]:
    """장착된 Skill의 슬래시 명령어 이름을 변경한다 (예: /역할추가 → /역할패널)."""
    close_old_connections()
    cur_norm = sanitize_command_name(current_name.lstrip('/'))
    new_norm = sanitize_command_name(new_name.lstrip('/'))
    if not new_name.strip().lstrip('/') or new_norm == 'skill':
        raise ValueError('유효한 새 명령어 이름을 입력해 주세요 (한글·영문 소문자·숫자·_-).')
    if new_norm in RESERVED_COMMANDS:
        raise ValueError(f'`/{new_norm}`은 기본 예약 명령어라 사용할 수 없습니다.')

    rows = list(
        BotInstalledSkill.objects.filter(bot_id=bot_id, skill__status=Skill.STATUS_ACTIVE)
        .select_related('skill')
    )
    target = None
    for row in rows:
        eff = sanitize_command_name(row.command_name or row.skill.name, fallback_id=row.skill_id)
        if eff == cur_norm or row.skill.name.lower() == current_name.strip().lstrip('/').lower():
            target = row
            break
    if target is None:
        raise ValueError(f'`/{cur_norm}` 명령어에 연결된 장착 Skill을 찾을 수 없습니다.')

    for row in rows:
        if row.pk == target.pk:
            continue
        other_eff = sanitize_command_name(row.command_name or row.skill.name, fallback_id=row.skill_id)
        if other_eff == new_norm:
            raise ValueError(f'`/{new_norm}` 명령어는 이미 `{row.skill.name}` Skill이 사용 중입니다.')

    old_eff = sanitize_command_name(target.command_name or target.skill.name, fallback_id=target.skill_id)
    target.command_name = new_norm
    target.save(update_fields=['command_name'])
    return {
        'old_name': old_eff,
        'new_name': new_norm,
        'skill_name': target.skill.name,
    }


# ---------------------------------------------------------------------------
# Discord Interactive Views (Approval + AI Skill Builder Buttons)
# ---------------------------------------------------------------------------

class ApprovalView(discord.ui.View):
    """고위험 작업 직전 Discord 채널에 띄우는 승인/취소 버튼."""

    def __init__(self, owner_discord_id: str, action: str):
        super().__init__(timeout=60)
        self.owner_discord_id = owner_discord_id
        self.action = action
        loop = asyncio.get_running_loop()
        self.decision: asyncio.Future[bool] = loop.create_future()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if _is_authorized_actor(self.owner_discord_id, interaction.user, interaction.guild):
            return True
        await interaction.response.send_message(
            '서버 관리자 또는 봇 등록 소유자만 승인할 수 있습니다.',
            ephemeral=True,
        )
        return False

    @discord.ui.button(label='승인 후 실행', style=discord.ButtonStyle.danger)
    async def approve(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not self.decision.done():
            self.decision.set_result(True)
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        await interaction.response.edit_message(
            content=f'✅ `{interaction.user.display_name}`님이 `{self.action}` 실행을 승인했습니다.',
            view=self,
        )
        self.stop()

    @discord.ui.button(label='취소', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not self.decision.done():
            self.decision.set_result(False)
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        await interaction.response.edit_message(
            content=f'🛑 `{interaction.user.display_name}`님이 `{self.action}` 실행을 취소했습니다.',
            view=self,
        )
        self.stop()

    async def on_timeout(self) -> None:
        if not self.decision.done():
            self.decision.set_result(False)


class SkillPlanApprovalView(discord.ui.View):
    """요청에 맞는 Tool과 수행 역할을 먼저 보여주고, 승인 후 Skill 생성을 진행하는 뷰."""

    def __init__(
        self,
        client: 'SkillCordBot',
        prompt: str,
        plan: dict[str, Any],
        owner_discord_id: str,
    ):
        super().__init__(timeout=180)
        self.client = client
        self.prompt = prompt
        self.plan = plan
        self.owner_discord_id = owner_discord_id
        self.approved_tools = [t['name'] for t in plan.get('matched_tools', [])]
        if not plan.get('can_build', False):
            self.approve_btn.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if _is_authorized_actor(self.owner_discord_id, interaction.user, interaction.guild):
            return True
        await interaction.response.send_message(
            '서버 관리자 또는 봇 등록 소유자만 Skill 생성을 승인할 수 있습니다.',
            ephemeral=True,
        )
        return False

    @discord.ui.button(label='승인하고 명령어 생성', style=discord.ButtonStyle.primary)
    async def approve_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        await interaction.response.edit_message(
            content=f'⏳ `{interaction.user.display_name}`님이 역할을 승인했습니다. 명령어를 구현하는 중입니다...',
            view=self,
        )
        embed, view, err = await self.client._build_ai_generation_response(
            self.prompt,
            approved_tools=self.approved_tools,
        )
        if err:
            await interaction.followup.send(f'❌ Skill 생성 실패: {err}')
            return
        await interaction.followup.send(embed=embed, view=view)
        self.stop()

    @discord.ui.button(label='취소', style=discord.ButtonStyle.secondary)
    async def cancel_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        await interaction.response.edit_message(
            content=f'🛑 `{interaction.user.display_name}`님이 Skill 생성을 취소했습니다.',
            view=self,
        )
        self.stop()


class GeneratedSkillActionView(discord.ui.View):
    """Discord에서 생성된 AI Skill 초안에 대한 [장착 / 공개 저장 / 바로 실행] 버튼."""

    def __init__(
        self,
        client: 'SkillCordBot',
        draft: dict[str, Any],
        owner_discord_id: str,
    ):
        super().__init__(timeout=300)
        self.client = client
        self.draft = draft
        self.owner_discord_id = owner_discord_id
        self.saved_skill_id: Optional[int] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if _is_authorized_actor(self.owner_discord_id, interaction.user, interaction.guild):
            return True
        await interaction.response.send_message(
            '서버 관리자 또는 봇 등록 소유자만 Skill을 저장·장착·실행할 수 있습니다.',
            ephemeral=True,
        )
        return False

    @discord.ui.button(label='내 봇에 장착', style=discord.ButtonStyle.primary)
    async def install_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=False)
        saved = await sync_to_async(_db_save_and_optionally_install_skill)(
            self.client.bot_id,
            self.draft,
            install_to_bot=True,
        )
        self.saved_skill_id = saved['skill_id']
        button.disabled = True
        await self.client.sync_commands(guild_id=interaction.guild_id)
        await interaction.followup.send(
            f'📥 `{saved["skill_name"]}` Skill을 내 봇에 장착하고 `/{saved["command_name"]}` 명령어로 등록했습니다!'
        )

    @discord.ui.button(label='마켓에 공개 저장', style=discord.ButtonStyle.secondary)
    async def publish_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=False)
        saved = await sync_to_async(_db_save_and_optionally_install_skill)(
            self.client.bot_id,
            self.draft,
            install_to_bot=False,
        )
        self.saved_skill_id = saved['skill_id']
        button.disabled = True
        await interaction.followup.send(
            f'🌐 `{saved["skill_name"]}` (ID: {saved["skill_id"]}) Skill을 SkillCord 마켓에 공개 저장했습니다.'
        )

    @discord.ui.button(label='지금 바로 실행', style=discord.ButtonStyle.success)
    async def run_btn(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=False)
        result = await self.client.run_steps_with_channel_approval(
            guild=interaction.guild,
            channel=interaction.channel,
            skill_id=self.saved_skill_id,
            skill_name=self.draft['name'],
            steps=self.draft['steps'],
            custom_config={},
            trigger_source=BotExecutionLog.SOURCE_SLASH,
            actor_name=interaction.user.display_name,
            actor_discord_id=str(interaction.user.id),
        )
        prefix = '✅' if result.status == 'success' else ('🛑' if result.status == 'cancelled' else '❌')
        await interaction.followup.send(f'{prefix} **{self.draft["name"]}** 실행 결과: {result.summary}')


# ---------------------------------------------------------------------------
# Per-Bot Discord Client
# ---------------------------------------------------------------------------

class SkillCordBot(discord.Client):
    """사용자 개인 토큰으로 실행되는 SkillCord Discord 봇."""

    def __init__(self, bot_id: int, owner_discord_id: str, target_guild_id: str, intents: discord.Intents):
        super().__init__(intents=intents)
        self.bot_id = bot_id
        self.owner_discord_id = owner_discord_id
        self.target_guild_id = target_guild_id
        self.tree = app_commands.CommandTree(self)
        self.ready_event = asyncio.Event()
        self.synced_commands: list[str] = []
        self.uses_privileged_intents = bool(intents.members or intents.message_content)
        self._register_builtin_commands()

    def _register_builtin_commands(self) -> None:
        bot_ref = self

        @self.tree.command(name='skills', description='내 봇에 장착·활성화된 Skill 목록을 확인합니다.')
        async def skills_cmd(interaction: discord.Interaction) -> None:
            items = await sync_to_async(_db_get_enabled_installations)(bot_ref.bot_id)
            if not items:
                await interaction.response.send_message(
                    '현재 활성화된 Skill이 없습니다. 웹 패널 또는 `/create_skill`로 Skill을 추가해 보세요.',
                    ephemeral=True,
                )
                return
            lines = [
                f'• `/{item["command_name"]}` (**{item["skill_name"]}**, 위험도: `{item["risk_level"]}`) — {item["description"]}'
                for item in items[:20]
            ]
            embed = discord.Embed(
                title='장착된 SkillCord Skill 목록',
                description='\n'.join(lines),
                color=discord.Color.blurple(),
            )
            await interaction.response.send_message(embed=embed)

        @self.tree.command(name='run', description='장착된 Skill 이름 또는 명령어로 실행합니다.')
        @app_commands.describe(command='실행할 Skill 이름 또는 명령어 별칭')
        async def run_cmd(interaction: discord.Interaction, command: str) -> None:
            items = await sync_to_async(_db_get_enabled_installations)(bot_ref.bot_id)
            needle = command.strip().lstrip('/').lower()
            matched = next(
                (
                    item
                    for item in items
                    if item['command_name'].lower() == needle or item['skill_name'].lower() == needle
                ),
                None,
            )
            if matched is None:
                await interaction.response.send_message(
                    f'`{command}` Skill을 찾을 수 없거나 비활성화 상태입니다. `/skills`로 목록을 확인해 주세요.',
                    ephemeral=True,
                )
                return
            if matched['risk_level'] == Skill.RISK_HIGH and not _is_authorized_actor(
                bot_ref.owner_discord_id, interaction.user, interaction.guild
            ):
                await interaction.response.send_message(
                    '고위험 Skill은 서버 관리자 또는 봇 등록 소유자만 실행할 수 있습니다.',
                    ephemeral=True,
                )
                return

            await interaction.response.defer(ephemeral=False)
            result = await bot_ref.run_steps_with_channel_approval(
                guild=interaction.guild,
                channel=interaction.channel,
                skill_id=matched['skill_id'],
                skill_name=matched['skill_name'],
                steps=matched['steps'],
                custom_config=matched['custom_config'],
                trigger_source=BotExecutionLog.SOURCE_SLASH,
                actor_name=interaction.user.display_name,
                actor_discord_id=str(interaction.user.id),
            )
            prefix = '✅' if result.status == 'success' else ('🛑' if result.status == 'cancelled' else '❌')
            await interaction.followup.send(f'{prefix} **{matched["skill_name"]}** 결과: {result.summary}')

        @self.tree.command(name='create_skill', description='요청에 맞는 Tool과 역할을 미리 확인하고 승인 후 AI Skill을 만듭니다.')
        @app_commands.describe(prompt='만들고 싶은 자동화 기능을 자연어로 입력하세요')
        async def create_skill_cmd(interaction: discord.Interaction, prompt: str) -> None:
            if not _is_authorized_actor(bot_ref.owner_discord_id, interaction.user, interaction.guild):
                await interaction.response.send_message(
                    '서버 관리자 또는 봇 등록 소유자만 AI Skill을 생성할 수 있습니다.',
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=False)
            embed, view = await bot_ref._build_ai_plan_response(prompt)
            await interaction.followup.send(embed=embed, view=view)

        @self.tree.command(name='rename_command', description='장착된 Skill의 슬래시 명령어 이름을 변경합니다 (예: 역할추가 → 역할패널).')
        @app_commands.describe(current='기존 명령어 이름', new_name='새 명령어 이름 (한글/영문/숫자/_/-)')
        async def rename_command_cmd(interaction: discord.Interaction, current: str, new_name: str) -> None:
            if not _is_authorized_actor(bot_ref.owner_discord_id, interaction.user, interaction.guild):
                await interaction.response.send_message(
                    '서버 관리자 또는 봇 등록 소유자만 명령어 이름을 수정할 수 있습니다.',
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=False)
            try:
                changed = await sync_to_async(_db_rename_installed_command)(
                    bot_ref.bot_id,
                    current,
                    new_name,
                )
                await bot_ref.sync_commands(guild_id=interaction.guild_id)
                await interaction.followup.send(
                    f'✅ `{changed["skill_name"]}` 명령어를 `/{changed["old_name"]}` → **`/{changed["new_name"]}`**(으)로 변경하고 동기화했습니다!'
                )
            except ValueError as exc:
                await interaction.followup.send(f'❌ 명령어 변경 실패: {exc}')

    async def _build_ai_plan_response(
        self,
        prompt: str,
    ) -> tuple[discord.Embed, SkillPlanApprovalView]:
        plan = await sync_to_async(_db_plan_skill_tools)(prompt)
        can_build = bool(plan.get('can_build'))
        color = (
            discord.Color.red()
            if not can_build
            else (discord.Color.orange() if plan.get('requires_approval') else discord.Color.blue())
        )
        embed = discord.Embed(
            title='Skill 생성 계획 미리보기' if can_build else '지원 범위 확인 필요',
            description=plan.get('role_summary', ''),
            color=color,
        )
        embed.add_field(name='요청 내용', value=prompt[:1024], inline=False)

        matched = plan.get('matched_tools') or []
        if matched:
            lines = [
                f'• `{t["name"]}` ({t["risk_label"]}) — {t["description"]}'
                for t in matched
            ]
            embed.add_field(name='탐색된 관련 Tools', value='\n'.join(lines)[:1024], inline=False)
        else:
            embed.add_field(name='탐색된 관련 Tools', value='일치하는 허용 Tool이 없습니다.', inline=False)

        missing = plan.get('missing_capabilities') or []
        if missing:
            embed.add_field(
                name='현재 지원하지 않는 기능',
                value='\n'.join(f'• {m}' for m in missing)[:1024],
                inline=False,
            )

        similar = plan.get('similar_skills') or []
        if similar:
            sim_text = '\n'.join(f'• **{s["name"]}** ({s["reason"]})' for s in similar)
            embed.add_field(name='기존 유사 Skill 참고', value=sim_text[:1024], inline=False)

        view = SkillPlanApprovalView(self, prompt, plan, self.owner_discord_id)
        return embed, view

    async def _build_ai_generation_response(
        self,
        prompt: str,
        approved_tools: Optional[list[str]] = None,
    ) -> tuple[Optional[discord.Embed], Optional[GeneratedSkillActionView], str]:
        gen = await sync_to_async(_db_generate_skill_draft)(self.bot_id, prompt, approved_tools)
        if not gen.get('ok'):
            return None, None, gen.get('error', '알 수 없는 오류')

        draft = gen['draft']
        steps_lines = [
            f'{s.get("order", idx)}. `{s.get("tool")}` `{s.get("args", {})}`'
            for idx, s in enumerate(draft.get('steps', []), start=1)
        ]
        embed = discord.Embed(
            title=f'✨ AI Skill 초안: {draft["name"]}',
            description=draft['description'],
            color=discord.Color.orange() if draft['risk_level'] == 'high' else discord.Color.green(),
        )
        embed.add_field(name='위험도', value=draft['risk_level'], inline=True)
        embed.add_field(
            name='승인 필요',
            value='예 (고위험)' if draft.get('requires_approval') else '아니오',
            inline=True,
        )
        embed.add_field(name='실행 단계', value='\n'.join(steps_lines)[:1024] or '없음', inline=False)

        similar = gen.get('similar_skills') or []
        if similar:
            sim_text = '\n'.join(f'• **{s["name"]}** ({s["reason"]})' for s in similar)
            embed.add_field(name='기존 유사 Skill 참고', value=sim_text[:1024], inline=False)

        view = GeneratedSkillActionView(self, draft, self.owner_discord_id)
        return embed, view, ''

    async def run_steps_with_channel_approval(
        self,
        *,
        guild: Any,
        channel: Any,
        skill_id: Optional[int],
        skill_name: str,
        steps: list[dict[str, Any]],
        custom_config: dict[str, Any],
        trigger_source: str,
        actor_name: str,
        actor_discord_id: str,
    ) -> SkillExecutionResult:
        async def approval_cb(action: str, ctx: dict[str, Any]) -> bool:
            if channel is None:
                return False
            targets = ctx.get('members') or []
            target_info = (
                f'대상 {len(targets)}명: ' + ', '.join(m.display_name for m in targets[:8])
                if targets
                else '지정된 대상 또는 단일 인자'
            )
            view = ApprovalView(self.owner_discord_id, action)
            await channel.send(
                f'⚠️ **고위험 작업 승인 요청** (`{skill_name}`)\n'
                f'• 작업: `{action}`\n'
                f'• {target_info}\n'
                f'• 60초 안에 서버 관리자 또는 봇 소유자가 승인해 주세요.',
                view=view,
            )
            return await view.decision

        result = await execute_skill_steps(
            guild=guild,
            channel=channel,
            steps=steps,
            custom_config=custom_config,
            approval_callback=approval_cb,
        )
        await sync_to_async(_db_record_execution_log)(
            self.bot_id,
            skill_id=skill_id,
            skill_name=skill_name,
            trigger_source=trigger_source,
            guild_id=str(getattr(guild, 'id', '') or ''),
            channel_id=str(getattr(channel, 'id', '') or ''),
            actor_name=actor_name,
            actor_discord_id=actor_discord_id,
            result=result,
        )
        return result

    async def sync_commands(self, guild_id: Optional[int] = None) -> list[str]:
        """DB에 장착된 활성 Skill들을 동적 슬래시 커맨드로 등록 후 Discord에 동기화한다."""
        for existing in list(self.tree.get_commands()):
            if existing.name not in RESERVED_COMMANDS:
                self.tree.remove_command(existing.name)

        items = await sync_to_async(_db_get_enabled_installations)(self.bot_id)
        seen_names = set(RESERVED_COMMANDS)
        registered: list[str] = sorted(RESERVED_COMMANDS)

        for item in items:
            cmd_name = item['command_name']
            if cmd_name in seen_names:
                cmd_name = sanitize_command_name(f"{cmd_name}_{item['skill_id']}", fallback_id=item['skill_id'])
            if cmd_name in seen_names:
                continue
            seen_names.add(cmd_name)
            registered.append(cmd_name)

            captured = dict(item)
            slash_params = infer_slash_params(captured['steps'], captured['custom_config'])
            captured['slash_params'] = slash_params
            self.tree.add_command(
                app_commands.Command(
                    name=cmd_name,
                    description=captured['description'][:100],
                    callback=self._make_skill_slash_callback(captured, slash_params),
                )
            )

        target_gid = guild_id or (int(self.target_guild_id) if self.target_guild_id.isdigit() else None)
        if target_gid:
            guild_obj = discord.Object(id=target_gid)
            self.tree.copy_global_to(guild=guild_obj)
            await self.tree.sync(guild=guild_obj)
        else:
            await self.tree.sync()

        self.synced_commands = registered
        return registered

    def _make_skill_slash_callback(
        self,
        item: dict[str, Any],
        slash_params: Optional[list[str]] = None,
    ):
        """Skill steps에 필요한 인자(member/role/channel)에 맞춰 Discord 슬래시 콜백을 생성한다."""
        bot_ref = self
        params = tuple(slash_params if slash_params is not None else infer_slash_params(item['steps'], item['custom_config']))

        async def _execute(
            interaction: discord.Interaction,
            *,
            member: Optional[discord.Member] = None,
            role: Optional[discord.Role] = None,
            channel: Optional[discord.TextChannel] = None,
        ) -> None:
            if item['risk_level'] == Skill.RISK_HIGH and not _is_authorized_actor(
                bot_ref.owner_discord_id, interaction.user, interaction.guild
            ):
                await interaction.response.send_message(
                    '고위험 Skill은 서버 관리자 또는 봇 등록 소유자만 실행할 수 있습니다.',
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=False)
            runtime_config = dict(item['custom_config'] or {})
            if role is not None:
                runtime_config['role_name'] = role.name
            if member is not None:
                runtime_config['user_id'] = str(member.id)
            if channel is not None:
                runtime_config['channel_id'] = str(channel.id)
            result = await bot_ref.run_steps_with_channel_approval(
                guild=interaction.guild,
                channel=channel or interaction.channel,
                skill_id=item['skill_id'],
                skill_name=item['skill_name'],
                steps=item['steps'],
                custom_config=runtime_config,
                trigger_source=BotExecutionLog.SOURCE_SLASH,
                actor_name=interaction.user.display_name,
                actor_discord_id=str(interaction.user.id),
            )
            prefix = '✅' if result.status == 'success' else ('🛑' if result.status == 'cancelled' else '❌')
            await interaction.followup.send(f'{prefix} **{item["skill_name"]}** 결과: {result.summary}')

        # from __future__ import annotations 환경에서도 discord.py가 실제 타입을 읽도록 명시적 어노테이션 부여
        if params == ('member',):
            async def _cb(interaction, member):
                await _execute(interaction, member=member)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'member': discord.Member, 'return': None}
            return app_commands.describe(member='대상 멤버 (@유저)')(_cb)

        if params == ('role',):
            async def _cb(interaction, role):
                await _execute(interaction, role=role)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'role': discord.Role, 'return': None}
            return app_commands.describe(role='대상 역할 (@역할)')(_cb)

        if params == ('channel',):
            async def _cb(interaction, channel):
                await _execute(interaction, channel=channel)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'channel': discord.TextChannel, 'return': None}
            return app_commands.describe(channel='대상 채널 (#채널)')(_cb)

        if params == ('member', 'role'):
            async def _cb(interaction, member, role):
                await _execute(interaction, member=member, role=role)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'member': discord.Member, 'role': discord.Role, 'return': None}
            return app_commands.describe(member='대상 멤버 (@유저)', role='대상 역할 (@역할)')(_cb)

        if params == ('member', 'channel'):
            async def _cb(interaction, member, channel):
                await _execute(interaction, member=member, channel=channel)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'member': discord.Member, 'channel': discord.TextChannel, 'return': None}
            return app_commands.describe(member='대상 멤버 (@유저)', channel='대상 채널 (#채널)')(_cb)

        if params == ('role', 'channel'):
            async def _cb(interaction, role, channel):
                await _execute(interaction, role=role, channel=channel)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'role': discord.Role, 'channel': discord.TextChannel, 'return': None}
            return app_commands.describe(role='대상 역할 (@역할)', channel='대상 채널 (#채널)')(_cb)

        if params == ('member', 'role', 'channel'):
            async def _cb(interaction, member, role, channel):
                await _execute(interaction, member=member, role=role, channel=channel)
            _cb.__annotations__ = {'interaction': discord.Interaction, 'member': discord.Member, 'role': discord.Role, 'channel': discord.TextChannel, 'return': None}
            return app_commands.describe(member='대상 멤버 (@유저)', role='대상 역할 (@역할)', channel='대상 채널 (#채널)')(_cb)

        async def _cb(interaction):
            await _execute(interaction)
        _cb.__annotations__ = {'interaction': discord.Interaction, 'return': None}
        return _cb

    async def on_ready(self) -> None:
        try:
            await self.sync_commands()
        except Exception as exc:  # pragma: no cover - live gateway sync
            logger.warning('Command sync failed for bot %s: %s', self.bot_id, exc)
        await sync_to_async(_db_update_bot_state)(
            self.bot_id,
            connection_status=Bot.STATUS_CONNECTED,
            discord_user_id=str(self.user.id) if self.user else '',
            discord_username=str(self.user) if self.user else '',
            last_error=(
                ''
                if self.uses_privileged_intents
                else f'기본 Intent로 연결됨 (슬래시 커맨드 사용 가능 · @봇 멘션/멤버 조회를 쓰려면 {INTENT_PORTAL_GUIDE})'
            ),
        )
        self.ready_event.set()

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return

        content = (message.content or '').strip()
        if not content:
            return

        # 1) !명령어 접두어 실행
        if content.startswith('!'):
            cmd = content[1:].split()[0].lower()
            items = await sync_to_async(_db_get_enabled_installations)(self.bot_id)
            matched = next(
                (i for i in items if i['command_name'].lower() == cmd or i['skill_name'].lower() == cmd),
                None,
            )
            if matched is None:
                return
            if matched['risk_level'] == Skill.RISK_HIGH and not _is_authorized_actor(
                self.owner_discord_id, message.author, message.guild
            ):
                await message.reply('고위험 Skill은 서버 관리자 또는 봇 등록 소유자만 실행할 수 있습니다.')
                return
            result = await self.run_steps_with_channel_approval(
                guild=message.guild,
                channel=message.channel,
                skill_id=matched['skill_id'],
                skill_name=matched['skill_name'],
                steps=matched['steps'],
                custom_config=matched['custom_config'],
                trigger_source=BotExecutionLog.SOURCE_MENTION,
                actor_name=message.author.display_name,
                actor_discord_id=str(message.author.id),
            )
            prefix = '✅' if result.status == 'success' else ('🛑' if result.status == 'cancelled' else '❌')
            await message.reply(f'{prefix} **{matched["skill_name"]}** 결과: {result.summary}')
            return

        # 2) @봇 멘션 자연어 요청 (장착 Skill 실행 또는 AI Skill 동적 생성)
        if self.user and self.user in message.mentions:
            prompt = content
            for token in (f'<@{self.user.id}>', f'<@!{self.user.id}>'):
                prompt = prompt.replace(token, '').strip()

            if not prompt:
                await message.reply(
                    '사용법: `/skills`(목록), `/run <명령>`(실행), `/create_skill <요청>` 또는 `@봇 <자연어 요청>`'
                )
                return

            items = await sync_to_async(_db_get_enabled_installations)(self.bot_id)
            matched = next(
                (i for i in items if i['command_name'].lower() == prompt.lower() or i['skill_name'].lower() == prompt.lower()),
                None,
            )
            if matched is not None:
                if matched['risk_level'] == Skill.RISK_HIGH and not _is_authorized_actor(
                    self.owner_discord_id, message.author, message.guild
                ):
                    await message.reply('고위험 Skill은 서버 관리자 또는 봇 등록 소유자만 실행할 수 있습니다.')
                    return
                result = await self.run_steps_with_channel_approval(
                    guild=message.guild,
                    channel=message.channel,
                    skill_id=matched['skill_id'],
                    skill_name=matched['skill_name'],
                    steps=matched['steps'],
                    custom_config=matched['custom_config'],
                    trigger_source=BotExecutionLog.SOURCE_MENTION,
                    actor_name=message.author.display_name,
                    actor_discord_id=str(message.author.id),
                )
                prefix = '✅' if result.status == 'success' else ('🛑' if result.status == 'cancelled' else '❌')
                await message.reply(f'{prefix} **{matched["skill_name"]}** 결과: {result.summary}')
                return

            if not _is_authorized_actor(self.owner_discord_id, message.author, message.guild):
                await message.reply('자연어 AI Skill 생성은 서버 관리자 또는 봇 등록 소유자만 요청할 수 있습니다.')
                return

            embed, view = await self._build_ai_plan_response(prompt)
            await message.reply(embed=embed, view=view)


# ---------------------------------------------------------------------------
# Background Event Loop & Multi-Bot Manager
# ---------------------------------------------------------------------------

@dataclass
class _BotRunner:
    client: SkillCordBot
    task: asyncio.Task
    last_error: str = ''


class DiscordBotManager:
    """Django 스레드와 격리된 asyncio 루프에서 여러 사용자 봇을 수명주기 관리한다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._runners: dict[int, _BotRunner] = {}

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            loop = asyncio.new_event_loop()
            ready = threading.Event()

            def _run_loop() -> None:
                asyncio.set_event_loop(loop)
                ready.set()
                loop.run_forever()

            thread = threading.Thread(target=_run_loop, name='skillcord-discord-runtime', daemon=True)
            thread.start()
            ready.wait(timeout=5)
            self._loop = loop
            self._thread = thread
            return loop

    def _build_intents(self, privileged: bool) -> discord.Intents:
        intents = discord.Intents.default()
        if privileged:
            intents.members = True
            intents.message_content = True
        return intents

    def start_bot(self, bot_id: int) -> dict[str, Any]:
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._start_bot_async(bot_id), loop)
        return fut.result(timeout=PRIVILEGED_START_TIMEOUT_SEC + BASIC_START_TIMEOUT_SEC + 5)

    async def _start_bot_async(self, bot_id: int) -> dict[str, Any]:
        existing = self._runners.get(bot_id)
        if existing and not existing.task.done() and not existing.client.is_closed():
            return self._status_dict(bot_id)

        info = await sync_to_async(_db_get_bot_start_info)(bot_id)
        token = info['token']
        if not token:
            raise ValueError('등록된 Discord Bot Token이 없습니다. 먼저 토큰을 저장해 주세요.')

        for privileged in (True, False):
            attempt_timeout = PRIVILEGED_START_TIMEOUT_SEC if privileged else BASIC_START_TIMEOUT_SEC
            client = SkillCordBot(
                bot_id=bot_id,
                owner_discord_id=info['owner_discord_id'],
                target_guild_id=info['guild_id'],
                intents=self._build_intents(privileged),
            )
            task = asyncio.create_task(client.start(token))
            runner = _BotRunner(client=client, task=task)
            self._runners[bot_id] = runner

            ready_wait = asyncio.create_task(client.ready_event.wait())
            _, pending = await asyncio.wait(
                {task, ready_wait},
                timeout=attempt_timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for p in pending:
                if p is ready_wait:
                    p.cancel()

            if client.ready_event.is_set():
                return self._status_dict(bot_id)

            exc = task.exception() if task.done() else TimeoutError('Discord 게이트웨이 연결 시간 초과')
            await self._cleanup_runner(bot_id)

            if isinstance(exc, (discord.PrivilegedIntentsRequired, TimeoutError)) and privileged:
                continue

            if isinstance(exc, discord.LoginFailure):
                msg = '유효하지 않은 Discord Bot Token입니다. Discord Developer Portal → 봇(Bot) 탭의 토큰을 다시 확인해 주세요.'
            elif isinstance(exc, TimeoutError):
                msg = f'Discord 게이트웨이 연결 시간 초과입니다. {INTENT_PORTAL_GUIDE}'
            else:
                msg = f'Discord 봇 연결 실패: {exc}'
            await sync_to_async(_db_update_bot_state)(
                bot_id,
                connection_status=Bot.STATUS_ERROR,
                last_error=msg,
            )
            raise RuntimeError(msg)

        raise RuntimeError('Discord 봇을 시작하지 못했습니다.')

    async def _cleanup_runner(self, bot_id: int) -> None:
        runner = self._runners.pop(bot_id, None)
        if not runner:
            return
        if not runner.client.is_closed():
            await runner.client.close()
        if not runner.task.done():
            runner.task.cancel()
            try:
                await runner.task
            except BaseException:
                pass

    def stop_bot(self, bot_id: int) -> dict[str, Any]:
        if self._loop is not None and self._loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self._stop_bot_async(bot_id), self._loop)
            fut.result(timeout=10)
        else:
            _db_update_bot_state(bot_id, connection_status=Bot.STATUS_DISCONNECTED, last_error='')
        return self.get_status(bot_id)

    async def _stop_bot_async(self, bot_id: int) -> None:
        await self._cleanup_runner(bot_id)
        await sync_to_async(_db_update_bot_state)(
            bot_id,
            connection_status=Bot.STATUS_DISCONNECTED,
            last_error='',
        )

    def sync_commands(self, bot_id: int) -> list[str]:
        runner = self._runners.get(bot_id)
        if not runner or self._loop is None or not self._loop.is_running() or runner.client.is_closed():
            return []
        fut = asyncio.run_coroutine_threadsafe(runner.client.sync_commands(), self._loop)
        return fut.result(timeout=10)

    def execute_from_web(
        self,
        bot_id: int,
        installation_id: int,
        *,
        guild_id: str = '',
        channel_id: str = '',
        actor_name: str = '',
    ) -> dict[str, Any]:
        runner = self._runners.get(bot_id)
        if not runner or self._loop is None or not self._loop.is_running() or runner.client.is_closed():
            raise RuntimeError('봇이 현재 오프라인입니다. 먼저 "봇 연결(실행)"을 눌러 봇을 켜 주세요.')

        fut = asyncio.run_coroutine_threadsafe(
            self._execute_from_web_async(
                runner.client,
                bot_id,
                installation_id,
                guild_id=guild_id,
                channel_id=channel_id,
                actor_name=actor_name,
            ),
            self._loop,
        )
        return fut.result(timeout=30)

    async def _execute_from_web_async(
        self,
        client: SkillCordBot,
        bot_id: int,
        installation_id: int,
        *,
        guild_id: str,
        channel_id: str,
        actor_name: str,
    ) -> dict[str, Any]:
        item = await sync_to_async(_db_get_installation_for_exec)(bot_id, installation_id)
        if item is None:
            raise ValueError('장착된 Skill을 찾을 수 없습니다.')
        if not item['is_executable']:
            raise ValueError('Discord 실행 단계(steps)가 없는 참고용 Skill입니다.')

        target_gid = guild_id.strip() or (client.target_guild_id or '').strip()
        guild = None
        if target_gid.isdigit():
            guild = client.get_guild(int(target_gid))
        if guild is None and client.guilds:
            guild = client.guilds[0]
        if guild is None:
            raise RuntimeError('봇이 접속한 Discord 서버(Guild)가 없습니다. 봇을 서버에 초대했는지 확인해 주세요.')

        channel = None
        if channel_id.strip().isdigit():
            cid = int(channel_id.strip())
            channel = guild.get_channel(cid)
            if channel is None:
                try:
                    channel = await guild.fetch_channel(cid)
                except Exception:
                    channel = None

        result = await execute_skill_steps(
            guild=guild,
            channel=channel,
            steps=item['steps'],
            custom_config=item['custom_config'],
            approval_callback=None,  # 웹 소유자가 사전 확인 모달 통과 후 실행
        )
        log_id = await sync_to_async(_db_record_execution_log)(
            bot_id,
            skill_id=item['skill_id'],
            skill_name=item['skill_name'],
            trigger_source=BotExecutionLog.SOURCE_WEB,
            guild_id=str(guild.id),
            channel_id=str(getattr(channel, 'id', '') or ''),
            actor_name=actor_name,
            actor_discord_id='',
            result=result,
        )
        return {
            'log_id': log_id,
            'guild_id': str(guild.id),
            'guild_name': guild.name,
            'status': result.status,
            'requires_approval': result.requires_approval,
            'summary': result.summary,
            'step_results': result.step_results,
        }

    def _status_dict(self, bot_id: int) -> dict[str, Any]:
        runner = self._runners.get(bot_id)
        if not runner or runner.task.done() or runner.client.is_closed():
            return {
                'is_running': False,
                'bot_user': '',
                'discord_user_id': '',
                'guilds': [],
                'synced_commands': [],
                'uses_privileged_intents': False,
            }
        client = runner.client
        return {
            'is_running': client.is_ready() and not client.is_closed(),
            'bot_user': str(client.user) if client.user else '',
            'discord_user_id': str(client.user.id) if client.user else '',
            'guilds': [{'id': str(g.id), 'name': g.name} for g in client.guilds],
            'synced_commands': list(client.synced_commands),
            'uses_privileged_intents': client.uses_privileged_intents,
        }

    def get_status(self, bot_id: int) -> dict[str, Any]:
        return self._status_dict(bot_id)

    def shutdown_all(self) -> None:
        if self._loop is None or not self._loop.is_running():
            return

        async def _close_all() -> None:
            for bid in list(self._runners.keys()):
                await self._cleanup_runner(bid)

        try:
            asyncio.run_coroutine_threadsafe(_close_all(), self._loop).result(timeout=5)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)


bot_manager = DiscordBotManager()
atexit.register(bot_manager.shutdown_all)
