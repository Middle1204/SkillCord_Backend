from django.urls import path

from . import views

urlpatterns = [
    path('generate-skill/', views.generate_skill_view, name='agent-generate-skill'),
]
