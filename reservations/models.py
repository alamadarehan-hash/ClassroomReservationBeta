from datetime import datetime, timedelta

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


# ---------- Rules ----------
MIN_DURATION_MINUTES = 30          # shortest reservation allowed
CHECKIN_EARLY_MINUTES = 0          # the Arrive button opens exactly at the start time (raise this to open it earlier)
NO_SHOW_MINUTES = 10               # not arrived this long after the start time -> automatically rejected
NO_SHOW_REASON = 'No-show: did not arrive within 10 minutes of the start time'
CHECKOUT_WARNING_MINUTES = 20      # "almost time to exit" warning is sent this long before the end time

STUDENT_MIN_PARTICIPANTS = 5       # students must reserve for at least this many people (faculty: no minimum)

PURPOSES = [                       # the "Purpose of reservation" dropdown
    'Class / Lecture',
    'Group Study',
    'Review Session',
    'Project Meeting',
    'Thesis / Capstone Consultation',
    'Presentation / Rehearsal',
    'Seminar / Workshop',
    'Organization Meeting / Activity',
    'Exam / Quiz',
    'Other (see additional notes)',
]

MAX_ACTIVE_RESERVATIONS = {'student': 1, 'faculty': 2}    # rooms a person may hold at the same time (admins: no limit)

def max_active_for(user):
    return MAX_ACTIVE_RESERVATIONS.get(getattr(user, 'role', None))

def min_participants_for(user):
    return STUDENT_MIN_PARTICIPANTS if getattr(user, 'role', None) == 'student' else 1

REJECTION_REASONS = [
    'Room is already reserved for another activity',
    'Room is under maintenance or unavailable',
    'Number of participants does not match the room capacity',
    'Purpose does not fit the room type or usage policy',
    'Reservation details are incomplete or unclear',
    'Conflicts with a school event or class schedule',
    'Requested time is outside operating hours',
]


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
    checked_in_at = models.DateTimeField(null=True, blank=True)       # "Arrive" time
    checked_out_at = models.DateTimeField(null=True, blank=True)      # "Exit" time
    checkout_warning_sent = models.BooleanField(default=False)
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
    def end_dt(self):
        return timezone.make_aware(datetime.combine(self.reservation_date, self.end_time))

    @property
    def can_check_in(self):
        """Arrive: opens at the start time and closes 10 minutes later (after that it is auto-rejected)."""
        now = timezone.localtime()
        return (self.status == self.Status.APPROVED and not self.checked_in_at
                and self.start_dt - timedelta(minutes=CHECKIN_EARLY_MINUTES) <= now
                < min(self.start_dt + timedelta(minutes=NO_SHOW_MINUTES), self.end_dt))

    @property
    def awaiting_arrival(self):
        """Approved and still in the future: the Arrive button is shown but cannot be clicked yet."""
        return (self.status == self.Status.APPROVED and not self.checked_in_at
                and timezone.localtime() < self.start_dt - timedelta(minutes=CHECKIN_EARLY_MINUTES))

    @property
    def in_room(self):
        return bool(self.checked_in_at and not self.checked_out_at)

    @property
    def can_check_out(self):
        # once the reservation is Completed (time is up or already exited) the Exit button is gone
        return self.in_room and self.status == self.Status.APPROVED

    @property
    def has_receipt(self):
        """A receipt exists only once an administrator has approved the reservation."""
        return self.status in (self.Status.APPROVED, self.Status.COMPLETED)

    @property
    def can_cancel(self):
        return self.status in (self.Status.PENDING, self.Status.APPROVED) and self.start_dt > timezone.localtime()