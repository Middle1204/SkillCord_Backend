from django.conf import settings
from django.db import models

from skills.models import Skill


class AgentGenerationLog(models.Model):
    """AI Skill 생성 요청 감사 및 토큰 사용량 로그."""

    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_SUCCESS, '성공'),
        (STATUS_FAILED, '실패'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='agent_generation_logs',
    )
    generated_skill = models.ForeignKey(
        Skill,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='generation_logs',
    )
    prompt = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    token_usage = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=40, blank=True, default='')
    error_message = models.TextField(blank=True, null=True)
    tool_sequence = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
