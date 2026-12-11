from django.db.models import Avg
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response

from skills.models import Skill
from skills.permissions import IsAuthorOrAdminOrReadOnly

from .models import Comment, Review, ReviewLike
from .serializers import CommentSerializer, ReviewSerializer


def _sync_skill_avg_rating(skill: Skill) -> None:
    avg = skill.reviews.aggregate(avg=Avg('rating'))['avg'] or 0.0
    skill.avg_rating = round(avg, 2)
    skill.save(update_fields=['avg_rating'])


class SkillReviewListCreateView(generics.ListCreateAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        return Review.objects.select_related('author').filter(
            skill_id=self.kwargs['skill_pk']
        )

    def perform_create(self, serializer):
        skill = get_object_or_404(
            Skill,
            pk=self.kwargs['skill_pk'],
            status=Skill.STATUS_ACTIVE,
        )
        if Review.objects.filter(skill=skill, author=self.request.user).exists():
            raise ValidationError({'detail': '이미 이 Skill에 대한 리뷰를 작성했습니다.'})
        serializer.save(skill=skill, author=self.request.user)
        _sync_skill_avg_rating(skill)


class ReviewDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Review.objects.select_related('author', 'skill')
    serializer_class = ReviewSerializer
    permission_classes = [IsAuthorOrAdminOrReadOnly]

    def perform_update(self, serializer):
        review = serializer.save()
        _sync_skill_avg_rating(review.skill)

    def perform_destroy(self, instance):
        skill = instance.skill
        instance.delete()
        _sync_skill_avg_rating(skill)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def toggle_review_like(request, pk: int):
    review = get_object_or_404(Review, pk=pk)
    like, created = ReviewLike.objects.get_or_create(user=request.user, review=review)
    if not created:
        like.delete()
        is_liked = False
    else:
        is_liked = True
    return Response(
        {
            'review_id': review.id,
            'is_liked': is_liked,
            'likes_count': review.likes.count(),
        },
        status=status.HTTP_200_OK,
    )


class ReviewCommentListCreateView(generics.ListCreateAPIView):
    serializer_class = CommentSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        return Comment.objects.select_related('author').filter(
            review_id=self.kwargs['review_pk']
        )

    def perform_create(self, serializer):
        review = get_object_or_404(Review, pk=self.kwargs['review_pk'])
        serializer.save(review=review, author=self.request.user)


class CommentDetailView(generics.DestroyAPIView):
    queryset = Comment.objects.select_related('author')
    serializer_class = CommentSerializer
    permission_classes = [IsAuthorOrAdminOrReadOnly]
