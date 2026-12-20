from django.conf import settings
from django.db import models

from skills.models import Skill


class Bot(models.Model):
    """사용자 개인 Discord 봇 등록 모델."""

    STATUS_DISCONNECTED = 'disconnected'
    STATUS_CONNECTED = 'connected'
    STATUS_ERROR = 'error'
    STATUS_CHOICES = [
        (STATUS_DISCONNECTED, '연결 해제'),
        (STATUS_CONNECTED, '연결됨'),
        (STATUS_ERROR, '연결 오류'),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='bots',
    )
    name = models.CharField(max_length=100)
    guild_id = models.CharField(max_length=30, blank=True, null=True)
    discord_user_id = models.CharField(max_length=30, blank=True)
    discord_username = models.CharField(max_length=100, blank=True)
    owner_discord_id = models.CharField(max_length=30, blank=True)
    encrypted_bot_token = models.TextField(blank=True)
    token_preview = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    connection_status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_DISCONNECTED,
    )
    last_error = models.TextField(blank=True)
    installed_skills = models.ManyToManyField(
        Skill,
        through='BotInstalledSkill',
        related_name='installed_bots',
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f'{self.name} ({self.owner.username})'


class BotInstalledSkill(models.Model):
    """내 봇에 장착된 Skill 목록 및 활성화 설정."""

    bot = models.ForeignKey(
        Bot,
        on_delete=models.CASCADE,
        related_name='skill_installations',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name='bot_installations',
    )
    is_enabled = models.BooleanField(default=True)
    command_name = models.CharField(max_length=32, blank=True)
    custom_config = models.JSONField(default=dict, blank=True)
    installed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['bot', 'skill'],
                name='unique_bot_installed_skill',
            )
        ]
        ordering = ['-installed_at']

    def __str__(self) -> str:
        return f'{self.bot.name} <- {self.skill.name}'


class BotExecutionLog(models.Model):
    """웹 패널 또는 Discord 봇에서 실행된 Skill 이력."""

    SOURCE_WEB = 'web'
    SOURCE_SLASH = 'discord_slash'
    SOURCE_MENTION = 'discord_mention'
    SOURCE_CHOICES = [
        (SOURCE_WEB, '웹 패널'),
        (SOURCE_SLASH, 'Discord 슬래시 명령'),
        (SOURCE_MENTION, 'Discord 멘션·접두어'),
    ]

    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_SUCCESS, '성공'),
        (STATUS_FAILED, '실패'),
        (STATUS_CANCELLED, '승인 취소/만료'),
    ]

    bot = models.ForeignKey(
        Bot,
        on_delete=models.CASCADE,
        related_name='execution_logs',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='execution_logs',
    )
    skill_name = models.CharField(max_length=100, blank=True)
    trigger_source = models.CharField(
        max_length=20,
        choices=SOURCE_CHOICES,
        default=SOURCE_WEB,
    )
    guild_id = models.CharField(max_length=30, blank=True)
    channel_id = models.CharField(max_length=30, blank=True)
    actor_name = models.CharField(max_length=100, blank=True)
    actor_discord_id = models.CharField(max_length=30, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_SUCCESS,
    )
    requires_approval = models.BooleanField(default=False)
    summary = models.TextField(blank=True)
    step_results = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f'{self.bot.name}:{self.skill_name} ({self.status})'
