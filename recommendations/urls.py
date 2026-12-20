from django.urls import path

from . import views

urlpatterns = [
    path('personal/', views.personal_recommendations, name='recommend-personal'),
    path('survey/', views.survey_recommendations, name='recommend-survey'),
    path('hub-search/', views.hub_search, name='recommend-hub-search'),
]
