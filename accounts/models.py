from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """SkillCord 서비스 사용자 모델."""

    ROLE_USER = 'user'
    ROLE_ADMIN = 'admin'
    ROLE_CHOICES = [
        (ROLE_USER, '일반 사용자'),
        (ROLE_ADMIN, '관리자'),
    ]

    nickname = models.CharField(max_length=50, blank=True)
    bio = models.TextField(blank=True)
    preferred_tags = models.JSONField(default=list, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_USER)
    following = models.ManyToManyField(
        'self',
        through='UserFollow',
        symmetrical=False,
        related_name='followers',
        blank=True,
    )

    def __str__(self) -> str:
        return self.nickname or self.username


class UserFollow(models.Model):
    """사용자 간 팔로우 관계."""

    follower = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='following_relations',
    )
    following = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='follower_relations',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['follower', 'following'],
                name='unique_user_follow',
            )
        ]

    def __str__(self) -> str:
        return f'{self.follower_id} -> {self.following_id}'
