from django.urls import path

from . import views

urlpatterns = [
    path('me/', views.my_bot_detail, name='my-bot-detail'),
    path('me/start/', views.my_bot_start, name='my-bot-start'),
    path('me/stop/', views.my_bot_stop, name='my-bot-stop'),
    path('me/sync-commands/', views.my_bot_sync_commands, name='my-bot-sync-commands'),
    path('me/logs/', views.my_bot_logs, name='my-bot-logs'),
    path('me/skills/', views.my_bot_skills, name='my-bot-skills'),
    path('me/skills/<int:pk>/', views.my_bot_skill_detail, name='my-bot-skill-detail'),
    path('me/skills/<int:pk>/execute/', views.my_bot_skill_execute, name='my-bot-skill-execute'),
]
