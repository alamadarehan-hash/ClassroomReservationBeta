from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from classrooms.models import Classroom, can_reserve_room
from notifications.models import Notification as N
from notifications.services import log_activity, notify, notify_admins
from .models import Reservation

S = Reservation.Status


def describe(r):
    return f'Room {r.classroom.room_number} ({r.classroom.building}) on {r.reservation_date:%b %d, %Y}, {r.start_time:%I:%M %p}–{r.end_time:%I:%M %p}'


def validate_slot(*, classroom, date, start, end, participants, exclude_pk=None,
                  statuses=(S.PENDING, S.APPROVED), allow_past=False, check_room_status=True, user=None):
    """Single source of truth for availability. Raises ValidationError({field: msg})."""
    errors, now = {}, timezone.localtime()
    if not allow_past and (date < now.date() or (date == now.date() and start <= now.time())):
        errors['reservation_date'] = 'You cannot reserve a date or time that has already passed.'
    if end <= start:
        errors['end_time'] = 'End time must be later than the start time.'
    if participants > classroom.capacity:
        errors['participants'] = f'This room holds a maximum of {classroom.capacity} people.'
    if user is not None and not can_reserve_room(user, classroom):
        errors['classroom'] = ('Students can only reserve lecture, studio, discussion and conference rooms. '
                               'Please choose another room.')
    elif check_room_status and classroom.status != Classroom.Status.AVAILABLE:
        errors['classroom'] = f'This classroom is currently {classroom.get_status_display().lower()} and cannot be reserved.'
    # ... the rest of the function (the clash check) is unchanged


def create_reservation(form, user):
    d = form.cleaned_data
    with transaction.atomic():
        classroom = Classroom.objects.select_for_update().get(pk=d['classroom'].pk)   # serialize bookings per room
        validate_slot(classroom=classroom, date=d['reservation_date'], start=d['start_time'],
                      end=d['end_time'], participants=d['participants'], user=user)   # re-check inside the lock
        res = form.save(commit=False)
        instant = user.role == 'faculty'                  # Faculty & Staff: confirmed immediately, no admin approval
        res.user, res.status = user, (S.APPROVED if instant else S.PENDING)
        if instant:
            res.reviewed_at = timezone.now()
        res.save()
    if instant:
        notify(user, 'Reservation confirmed', f'Your reservation for {describe(res)} is confirmed. You can view and download your receipt in My Reservations.', N.Type.APPROVED)
        notify_admins('Faculty reservation confirmed', f'{user.display_name} reserved {describe(res)} (instant booking, no approval needed).', N.Type.INFO)
    else:
        notify(user, 'Reservation submitted', f'Your request for {describe(res)} is pending approval.', N.Type.SUBMITTED)
        notify_admins('New reservation request', f'{user.display_name} requested {describe(res)}.')
    log_activity(user, 'reservation_created', f'Reservation #{res.pk}: {describe(res)}')
    return res


def approve_reservation(pk, admin):
    with transaction.atomic():
        res = Reservation.objects.select_for_update().select_related('classroom', 'user').get(pk=pk)
        if res.status != S.PENDING:
            raise ValidationError('Only pending requests can be approved.')
        Classroom.objects.select_for_update().get(pk=res.classroom_id)
        validate_slot(classroom=res.classroom, date=res.reservation_date, start=res.start_time, end=res.end_time,
                      participants=res.participants, exclude_pk=res.pk, statuses=(S.APPROVED,))
        res.status, res.reviewed_by, res.reviewed_at, res.rejection_reason = S.APPROVED, admin, timezone.now(), ''
        res.save()
    notify(res.user, 'Reservation approved', f'Your reservation for {describe(res)} was approved. You can now view and download your receipt in My Reservations.', N.Type.APPROVED)
    log_activity(admin, 'reservation_approved', f'Approved #{res.pk}')
    return res


def reject_reservation(pk, admin, reason):
    res = Reservation.objects.select_related('classroom', 'user').get(pk=pk)
    if res.status != S.PENDING:
        raise ValidationError('Only pending requests can be rejected.')
    res.status, res.reviewed_by, res.reviewed_at, res.rejection_reason = S.REJECTED, admin, timezone.now(), reason
    res.save()
    notify(res.user, 'Reservation rejected', f'Your reservation for {describe(res)} was rejected. Reason: {reason}', N.Type.REJECTED)
    log_activity(admin, 'reservation_rejected', f'Rejected #{res.pk}: {reason}')
    return res


def cancel_reservation(res, actor):
    if not res.can_cancel:
        raise ValidationError('This reservation can no longer be cancelled.')
    was_approved = res.status == S.APPROVED
    res.status = S.CANCELLED
    res.save(update_fields=['status', 'updated_at'])
    notify(res.user, 'Reservation cancelled', f'Your reservation for {describe(res)} was cancelled.', N.Type.CANCELLED)
    if was_approved and actor == res.user:
        notify_admins('Reservation cancelled', f'{res.user.display_name} cancelled {describe(res)}.', N.Type.CANCELLED)
    log_activity(actor, 'reservation_cancelled', f'Cancelled #{res.pk}')