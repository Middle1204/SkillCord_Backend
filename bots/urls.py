from django.urls import path

from . import views

urlpatterns = [
    path('me/', views.my_bot_detail, name='my-bot-detail'),
    path('me/skills/', views.my_bot_skills, name='my-bot-skills'),
    path('me/skills/<int:pk>/', views.my_bot_skill_detail, name='my-bot-skill-detail'),
]
