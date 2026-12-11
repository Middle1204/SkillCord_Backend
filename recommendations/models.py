from django.conf import settings
from django.db import models

from skills.models import Skill


class UserActivityLog(models.Model):
    """추천 알고리즘에 활용되는 사용자 행동 로그."""

    ACTION_VIEW = 'view'
    ACTION_LIKE = 'like'
    ACTION_BOOKMARK = 'bookmark'
    ACTION_INSTALL = 'install'
    ACTION_EXECUTE = 'execute'
    ACTION_CHOICES = [
        (ACTION_VIEW, '조회'),
        (ACTION_LIKE, '좋아요'),
        (ACTION_BOOKMARK, '북마크'),
        (ACTION_INSTALL, '봇 장착'),
        (ACTION_EXECUTE, '실행'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='activity_logs',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name='activity_logs',
    )
    action_type = models.CharField(max_length=20, choices=ACTION_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
