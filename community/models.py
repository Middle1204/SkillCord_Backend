from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from skills.models import Skill


class Review(models.Model):
    """Skill 사용 후기 및 별점 (1인 1리뷰)."""

    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    title = models.CharField(max_length=120)
    content = models.TextField()
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    likes = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through='ReviewLike',
        related_name='liked_reviews',
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['skill', 'author'],
                name='unique_skill_review_per_author',
            )
        ]
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f'{self.skill.name} - {self.rating}점 ({self.author.username})'


class ReviewLike(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    review = models.ForeignKey(Review, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'review'], name='unique_review_like')
        ]


class Comment(models.Model):
    """리뷰에 대한 댓글."""

    review = models.ForeignKey(
        Review,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self) -> str:
        return f'{self.author.username}: {self.content[:20]}'
