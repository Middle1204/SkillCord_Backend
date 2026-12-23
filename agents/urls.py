from django.urls import path

from . import views

urlpatterns = [
    path('plan-skill/', views.plan_skill_view, name='agent-plan-skill'),
    path('generate-skill/', views.generate_skill_view, name='agent-generate-skill'),
]
