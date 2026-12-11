from django.urls import path

from . import views

urlpatterns = [
    path(
        'skills/<int:skill_pk>/reviews/',
        views.SkillReviewListCreateView.as_view(),
        name='skill-review-list-create',
    ),
    path(
        'reviews/<int:pk>/',
        views.ReviewDetailView.as_view(),
        name='review-detail',
    ),
    path(
        'reviews/<int:pk>/like/',
        views.toggle_review_like,
        name='review-toggle-like',
    ),
    path(
        'reviews/<int:review_pk>/comments/',
        views.ReviewCommentListCreateView.as_view(),
        name='review-comment-list-create',
    ),
    path(
        'comments/<int:pk>/',
        views.CommentDetailView.as_view(),
        name='comment-detail',
    ),
]
