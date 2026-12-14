from django.urls import path

from . import views

urlpatterns = [
    path('', views.SessionListCreateView.as_view(), name='session-list-create'),
    path('<int:pk>/', views.SessionDetailView.as_view(), name='session-detail'),
    path('<int:pk>/assign/', views.AssignView.as_view(), name='session-assign'),
    path('<int:pk>/accept/', views.AcceptView.as_view(), name='session-accept'),
    path('<int:pk>/start/', views.StartView.as_view(), name='session-start'),
    path('<int:pk>/bill/', views.BillView.as_view(), name='session-bill'),
    path('<int:pk>/end/', views.EndView.as_view(), name='session-end'),
]
