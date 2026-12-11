from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):

    fieldsets = UserAdmin.fieldsets + (
        (
            'Reservation profile',
            {
                'fields': (
                    'role',
                    'department',
                    'student_or_employee_id',
                    'profile_picture'
                )
            }
        ),
    )

    add_fieldsets = UserAdmin.add_fieldsets + (
        (
            'Reservation profile',
            {
                'fields': (
                    'email',
                    'role',
                    'department',
                    'student_or_employee_id'
                )
            }
        ),
    )

    list_display = ('username', 'email', 'role', 'is_active')
    list_filter = ('role', 'is_active')