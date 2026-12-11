from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views
from .forms import StyledPasswordResetForm, StyledSetPasswordForm


urlpatterns = [
    path('', views.LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),   # POST only

    path(
        'password-reset/',
        auth_views.PasswordResetView.as_view(
            template_name='authentication/password_reset_form.html',
            form_class=StyledPasswordResetForm,
            success_url=reverse_lazy('password_reset_done')
        ),
        name='password_reset'
    ),

    path(
        'password-reset/sent/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='authentication/password_reset_done.html'
        ),
        name='password_reset_done'
    ),

    path(
        'reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='authentication/password_reset_confirm.html',
            form_class=StyledSetPasswordForm,
            success_url=reverse_lazy('password_reset_complete')
        ),
        name='password_reset_confirm'
    ),

    path(
        'reset/done/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='authentication/password_reset_complete.html'
        ),
        name='password_reset_complete'
    ),

    path(
        'manage/users/<int:pk>/verify-email/',
        views.user_send_verification,
        name='user_send_verification'
    ),

    path(
        'verify-email/<str:token>/',
        views.verify_email,
        name='verify_email'
    ),

    path(
        'verify-email/',
        views.resend_verification,
        name='resend_verification'
    ),

    path('profile/', views.profile, name='profile'),
    path('profile/password/', views.PasswordChange.as_view(), name='password_change'),

    path('manage/users/', views.user_list, name='user_list'),
    path('manage/users/add/', views.user_create, name='user_create'),
    path('manage/users/import/', views.user_csv_import, name='user_csv_import'),                    # NEW
    path('manage/users/import/template/', views.user_csv_template, name='user_csv_template'),       # NEW
    path('manage/users/<int:pk>/edit/', views.user_edit, name='user_edit'),
    path('manage/users/<int:pk>/toggle/', views.user_toggle, name='user_toggle'),
    path('manage/users/<int:pk>/reset-password/', views.user_reset_password, name='user_reset_password'),
]