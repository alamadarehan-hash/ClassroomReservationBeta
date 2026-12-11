from django.contrib.auth.models import AbstractUser
from django.core.validators import FileExtensionValidator
from django.db import models


class User(AbstractUser):

    class Role(models.TextChoices):
        STUDENT = 'student', 'Student'
        FACULTY = 'faculty', 'Faculty & Staff'
        ADMIN = 'admin', 'Administrator'

    email = models.EmailField('email address', unique=True)
    email_verified = models.BooleanField('email verified', default=False)
    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.STUDENT,
        db_index=True
    )
    department = models.CharField('Department / Course', max_length=120, blank=True)
    student_or_employee_id = models.CharField('Student / Employee ID', max_length=30, blank=True)

    profile_picture = models.ImageField(
        upload_to='profiles/',
        blank=True,
        null=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])]
    )

    class Meta:
        ordering = ['first_name', 'last_name', 'username']

    def save(self, *args, **kwargs):
        if self.is_superuser:                 # createsuperuser always yields an administrator
            self.role = self.Role.ADMIN

        if self.role == self.Role.ADMIN:      # administrators do not need to verify their email
            self.email_verified = True

        super().save(*args, **kwargs)

    @property
    def is_admin_role(self):
        return self.role == self.Role.ADMIN

    @property
    def display_name(self):
        return self.get_full_name() or self.username