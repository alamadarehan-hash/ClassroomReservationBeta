from datetime import datetime

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class ReservationQuerySet(models.QuerySet):
    def sync_completed(self):
        """Approved reservations whose end time has passed become Completed."""
        now = timezone.localtime()
        return self.filter(status='approved').filter(
            Q(reservation_date__lt=now.date()) |
            Q(reservation_date=now.date(), end_time__lte=now.time())
        ).update(status='completed')


class Reservation(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        CANCELLED = 'cancelled', 'Cancelled'
        COMPLETED = 'completed', 'Completed'

    # PROTECT keeps history: users are deactivated (never deleted); rooms with history cannot be deleted
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='reservations')
    classroom = models.ForeignKey('classrooms.Classroom', on_delete=models.PROTECT, related_name='reservations')
    reservation_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    purpose = models.CharField(max_length=200)
    participants = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    additional_notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    rejection_reason = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='reviewed_reservations')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reminder_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ReservationQuerySet.as_manager()

    class Meta:
        ordering = ['-reservation_date', '-start_time']
        constraints = [models.CheckConstraint(condition=Q(end_time__gt=F('start_time')),
                                              name='reservation_end_after_start')]
        indexes = [
            models.Index(fields=['classroom', 'reservation_date', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f'#{self.pk} {self.classroom} {self.reservation_date}'

    @property
    def start_dt(self):
        return timezone.make_aware(datetime.combine(self.reservation_date, self.start_time))

    @property
    def has_receipt(self):
        """A receipt exists only once an administrator has approved the reservation."""
        return self.status in (self.Status.APPROVED, self.Status.COMPLETED)

    @property
    def can_cancel(self):
        return self.status in (self.Status.PENDING, self.Status.APPROVED) and self.start_dt > timezone.localtime()