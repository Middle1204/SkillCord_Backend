from django.urls import path

from . import views

urlpatterns = [
    path('auth/me/', views.my_profile, name='my-profile'),
    path('auth/discord/login/', views.discord_login_url, name='discord-login-url'),
    path('auth/discord/callback/', views.discord_callback, name='discord-callback'),
    path('auth/discord/guilds/', views.discord_guilds, name='discord-guilds'),
    path('users/<str:username>/', views.user_profile_detail, name='user-profile-detail'),
    path('users/<str:username>/follow/', views.toggle_follow, name='user-toggle-follow'),
]
