from django.urls import path
from . import views

app_name = 'reservations'
urlpatterns = [
    path('reserve/', views.reserve, name='reserve'),
    path('mine/', views.my_reservations, name='mine'),
    path('mine/<int:pk>/cancel/', views.cancel, name='cancel'),
    path('receipt/<int:pk>/', views.receipt, name='receipt'),
    path('receipt/<int:pk>/download/', views.receipt_pdf, name='receipt_pdf'),
    path('receipt/<int:pk>/qr/', views.receipt_qr, name='receipt_qr'),
    path('scan/', views.scan, name='scan'),
    path('verify/<str:token>/', views.verify, name='verify'),
    path('check/', views.check_availability, name='check'),
    path('live/', views.live, name='live'),
    path('mine/<int:pk>/check-in/', views.check_in, name='check_in'),
    path('mine/<int:pk>/check-out/', views.check_out, name='check_out'),
    path('manage/', views.manage, name='manage'),
    path('manage/export/', views.export_csv, name='export'),
    path('manage/<int:pk>/approve/', views.approve, name='approve'),
    path('manage/<int:pk>/reject/', views.reject, name='reject'),
    path('manage/<int:pk>/edit/', views.edit, name='edit'),
    path('manage/<int:pk>/delete/', views.delete, name='delete'),
]