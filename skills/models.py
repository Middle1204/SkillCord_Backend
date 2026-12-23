from django.conf import settings
from django.db import models


class Category(models.Model):
    """Skill 분류 카테고리."""

    name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=50, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = 'categories'

    def __str__(self) -> str:
        return self.name


class Skill(models.Model):
    """500+ 공개 카탈로그 및 AI 생성 Skill 모델."""

    RISK_LOW = 'low'
    RISK_MEDIUM = 'medium'
    RISK_HIGH = 'high'
    RISK_CHOICES = [
        (RISK_LOW, '낮음'),
        (RISK_MEDIUM, '보통'),
        (RISK_HIGH, '높음(승인 필요)'),
    ]

    SOURCE_COLLECTED = 'collected'
    SOURCE_AI = 'ai_generated'
    SOURCE_CHOICES = [
        (SOURCE_COLLECTED, '수집 데이터'),
        (SOURCE_AI, 'AI 생성'),
    ]

    STATUS_ACTIVE = 'active'
    STATUS_INACTIVE = 'inactive'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, '활성'),
        (STATUS_INACTIVE, '비활성'),
    ]

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_skills',
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='skills',
    )
    name = models.CharField(max_length=100)
    description = models.TextField()
    tags = models.JSONField(default=list, blank=True)
    steps = models.JSONField(default=list)
    required_tools = models.JSONField(default=list)
    risk_level = models.CharField(max_length=10, choices=RISK_CHOICES, default=RISK_LOW)
    source_type = models.CharField(
        max_length=20,
        choices=SOURCE_CHOICES,
        default=SOURCE_COLLECTED,
    )
    is_executable = models.BooleanField(default=False)
    source_url = models.URLField(blank=True, null=True)
    avg_rating = models.DecimalField(max_digits=3, decimal_places=2, default=0.00)
    view_count = models.PositiveIntegerField(default=0)
    use_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    is_public = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)

    likes = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through='SkillLike',
        related_name='liked_skills',
        blank=True,
    )
    bookmarks = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through='SkillBookmark',
        related_name='bookmarked_skills',
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return self.name


class SkillLike(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'skill'], name='unique_skill_like')
        ]


class SkillBookmark(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'skill'], name='unique_skill_bookmark')
        ]
