from django.urls import path
from . import api_views
from . import views

urlpatterns = [
    path('create/', api_views.CreateEmergencyAPIView.as_view(), name='api-emergency-create'),
    path('status/', api_views.EmergencyStatusAPIView.as_view(), name='api-emergency-status'),
    path('<int:pk>/', api_views.EmergencyDetailAPIView.as_view(), name='api-emergency-detail'),
    path('<int:pk>/accept/', api_views.AcceptEmergencyAPIView.as_view(), name='api-emergency-accept'),
    path('<int:pk>/resident-choice/', api_views.ResidentChoiceAPIView.as_view(), name='api-emergency-resident-choice'),
    path('<int:pk>/close/', api_views.CloseEmergencyAPIView.as_view(), name='api-emergency-close'),
    path('smart-radar/', views.smart_sos_radar, name='api-smart-radar'),
]
