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
    encrypted_bot_token = models.TextField(blank=True)
    token_preview = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    connection_status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_DISCONNECTED,
    )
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
