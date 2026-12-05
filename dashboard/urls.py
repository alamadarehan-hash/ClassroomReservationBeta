from django.urls import path
from . import views

app_name = 'dashboard'
urlpatterns = [
    path('dashboard/', views.home, name='home'),
    path('dashboard/user/', views.user_dashboard, name='user'),
    path('dashboard/calendar/', views.calendar_events, name='calendar'),
    path('manage/', views.admin_dashboard, name='admin'),
    path('manage/chart-data/', views.chart_data, name='chart'),
]