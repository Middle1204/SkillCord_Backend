from django.urls import path

from . import views

urlpatterns = [
    path('auth/me/', views.my_profile, name='my-profile'),
    path('users/<str:username>/', views.user_profile_detail, name='user-profile-detail'),
    path('users/<str:username>/follow/', views.toggle_follow, name='user-toggle-follow'),
]
