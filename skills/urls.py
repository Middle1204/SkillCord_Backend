from django.urls import path

from recommendations.views import similar_skills

from . import views

urlpatterns = [
    path('categories/', views.CategoryListView.as_view(), name='category-list'),
    path('skills/', views.SkillListCreateView.as_view(), name='skill-list-create'),
    path('skills/<int:pk>/', views.SkillDetailView.as_view(), name='skill-detail'),
    path('skills/<int:pk>/like/', views.toggle_skill_like, name='skill-toggle-like'),
    path('skills/<int:pk>/bookmark/', views.toggle_skill_bookmark, name='skill-toggle-bookmark'),
    path('skills/<int:pk>/similar/', similar_skills, name='skill-similar'),
    path('skills/publish-check/', views.publish_check, name='skill-publish-check'),
    path('skills/<int:pk>/publish/', views.publish_skill, name='skill-publish'),
    path('skills/<int:pk>/review-summary/', views.review_summary, name='skill-review-summary'),
]
