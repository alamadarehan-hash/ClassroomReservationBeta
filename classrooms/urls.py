from django.urls import path
from . import views

app_name = 'classrooms'
urlpatterns = [
    path('', views.browse, name='browse'),
    path('<int:pk>/info/', views.room_info, name='info'),
    path('building/<int:pk>/rooms/', views.building_rooms, name='building_rooms'),
    path('manage/buildings/', views.buildings, name='buildings'),
    path('manage/buildings/<int:pk>/', views.building_detail, name='building'),
    path('manage/', views.manage, name='manage'),
    path('manage/add/', views.room_form, name='add'),
    path('manage/<int:pk>/edit/', views.room_form, name='edit'),
    path('manage/<int:pk>/delete/', views.room_delete, name='delete'),
    path('manage/buildings/<int:pk>/delete/', views.building_delete, name='building_delete'),
]