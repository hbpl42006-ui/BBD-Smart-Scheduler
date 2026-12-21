from django.urls import path

from . import views

urlpatterns = [
    path('api/broadcasts/options/', views.BroadcastOptions.as_view()),
    path('api/broadcasts/preview/', views.BroadcastPreview.as_view()),
    path('api/broadcasts/', views.BroadcastList.as_view()),
    path('api/broadcasts/<uuid:pk>/', views.BroadcastDetail.as_view()),
    path('api/broadcasts/<uuid:pk>/retry-failed/', views.BroadcastRetryFailed.as_view()),
]
