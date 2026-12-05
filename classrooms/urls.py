from django.urls import path
from . import views

app_name = 'classrooms'
urlpatterns = [
    path('', views.browse, name='browse'),
    path('<int:pk>/info/', views.room_info, name='info'),
    path('manage/', views.manage, name='manage'),
    path('manage/add/', views.room_form, name='add'),
    path('manage/<int:pk>/edit/', views.room_form, name='edit'),
    path('manage/<int:pk>/delete/', views.room_delete, name='delete'),
]