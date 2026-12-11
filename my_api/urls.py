from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/auth/', include('dj_rest_auth.urls')),
    path('api/auth/signup/', include('dj_rest_auth.registration.urls')),
    path('api/', include('accounts.urls')),
    path('api/bots/', include('bots.urls')),
    path('api/', include('skills.urls')),
    path('api/', include('community.urls')),
    path('api/agents/', include('agents.urls')),
    path('api/recommendations/', include('recommendations.urls')),
]
