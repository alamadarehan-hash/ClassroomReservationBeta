from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from classrooms.models import Classroom, can_reserve_room
from notifications.models import Notification as N
from notifications.services import log_activity, notify, notify_admins
from .models import (CHECKOUT_WARNING_MINUTES, MIN_DURATION_MINUTES, NO_SHOW_MINUTES, NO_SHOW_REASON,
                     Reservation, max_active_for, min_participants_for)

S = Reservation.Status


def describe(r):
    return f'Room {r.classroom.room_number} ({r.classroom.building}) on {r.reservation_date:%b %d, %Y}, {r.start_time:%I:%M %p}–{r.end_time:%I:%M %p}'


def active_reservations(user):
    """Pending or approved reservations that have not finished yet (not ended, not exited)."""
    now = timezone.localtime()
    return Reservation.objects.filter(user=user, status__in=[S.PENDING, S.APPROVED], checked_out_at__isnull=True).filter(
        Q(reservation_date__gt=now.date()) | Q(reservation_date=now.date(), end_time__gt=now.time()))


def validate_slot(*, classroom, date, start, end, participants, exclude_pk=None,
                  statuses=(S.PENDING, S.APPROVED), allow_past=False, check_room_status=True, user=None):
    """Single source of truth for availability. Raises ValidationError({field: msg})."""
    errors, now = {}, timezone.localtime()
    if not allow_past and (date < now.date() or (date == now.date() and start <= now.time())):
        errors['reservation_date'] = 'You cannot reserve a date or time that has already passed.'
    if end <= start:
        errors['end_time'] = 'End time must be later than the start time.'
    elif datetime.combine(date, end) - datetime.combine(date, start) < timedelta(minutes=MIN_DURATION_MINUTES):
        errors['end_time'] = f'The minimum reservation time is {MIN_DURATION_MINUTES} minutes.'
    limit = max_active_for(user) if user is not None else None
    if limit is not None:
        have = active_reservations(user).count()
        if have >= limit:
            who = 'Students' if user.role == 'student' else 'Faculty & Staff'
            errors['__all__'] = (f'You already have {have} active reservation{"s" if have != 1 else ""}. {who} can only reserve '
                                 f'{limit} room{"s" if limit != 1 else ""} at a time. Cancel or finish your current '
                                 f'reservation first.')
    if user is not None and participants < min_participants_for(user):
        errors['participants'] = f'Students must reserve for at least {min_participants_for(user)} participants.'
    elif participants > classroom.capacity:
        errors['participants'] = f'This room holds a maximum of {classroom.capacity} people.'
    if user is not None and not can_reserve_room(user, classroom):
        errors['classroom'] = ('Students can only reserve lecture, studio, discussion and conference rooms. '
                               'Please choose another room.')
    elif check_room_status and classroom.status != Classroom.Status.AVAILABLE:
        errors['classroom'] = f'This classroom is currently {classroom.get_status_display().lower()} and cannot be reserved.'
    if 'end_time' not in errors:
        clash = Reservation.objects.filter(classroom=classroom, reservation_date=date, status__in=statuses,
                                           checked_out_at__isnull=True,      # people who already exited free the room
                                           start_time__lt=end, end_time__gt=start)
        if exclude_pk:
            clash = clash.exclude(pk=exclude_pk)
        c = clash.first()
        if c:
            errors.setdefault('__all__', f'Room {classroom.room_number} is already booked from {c.start_time:%I:%M %p} '
                                         f'to {c.end_time:%I:%M %p} on that date. Please choose another time or room.')
    if errors:
        raise ValidationError(errors)


def create_reservation(form, user):
    d = form.cleaned_data
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)                 # serialize one person's bookings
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


# ---------- Arrive / Exit tracker ----------
def check_in(res, user):
    """The person presses Arrive."""
    with transaction.atomic():
        res = Reservation.objects.select_for_update().select_related('classroom', 'user').get(pk=res.pk)
        if res.user_id != user.pk:
            raise ValidationError('You can only mark your own reservation as arrived.')
        if res.checked_in_at:
            raise ValidationError('You have already arrived.')
        if not res.can_check_in:
            raise ValidationError(f'You can press Arrive from the start time until {NO_SHOW_MINUTES} minutes after it.')
        res.checked_in_at = timezone.now()
        res.save(update_fields=['checked_in_at', 'updated_at'])
    notify_admins('Arrived', f'{res.user.display_name} has arrived at {describe(res)}.', N.Type.INFO)
    log_activity(user, 'check_in', f'Arrived for #{res.pk}')
    return res


def check_out(res, user):
    """The person presses Exit: the booking ends and the room is free again."""
    with transaction.atomic():
        res = Reservation.objects.select_for_update().select_related('classroom', 'user').get(pk=res.pk)
        if res.user_id != user.pk:
            raise ValidationError('You can only exit your own reservation.')
        if not res.can_check_out:
            raise ValidationError('You have not arrived for this reservation.')
        res.checked_out_at = timezone.now()
        res.status = S.COMPLETED                      # the booking is over, so the room is free again right away
        res.save(update_fields=['checked_out_at', 'status', 'updated_at'])
    notify_admins('Exited', f'{res.user.display_name} has exited {describe(res)}. The room is now available.', N.Type.INFO)
    log_activity(user, 'check_out', f'Exited #{res.pk}')
    return res


def auto_reject_no_shows(force=False):
    """Approved reservations nobody arrived for within 10 minutes of the start time are rejected automatically,
    which frees the room. Called by the live-update poll (throttled to every 10 seconds) and send_reminders."""
    if not force and not cache.add('no-show-lock', 1, 10):
        return 0
    cutoff = timezone.localtime() - timedelta(minutes=NO_SHOW_MINUTES)
    late = Reservation.objects.filter(status=S.APPROVED, checked_in_at__isnull=True,
                                      reservation_date=cutoff.date(), start_time__lte=cutoff.time()
                                      ).select_related('classroom', 'user')
    count = 0
    for r in late:
        now = timezone.now()
        # claim it atomically so two browsers polling at once cannot reject it twice
        if Reservation.objects.filter(pk=r.pk, status=S.APPROVED, checked_in_at__isnull=True).update(
                status=S.REJECTED, rejection_reason=NO_SHOW_REASON, reviewed_at=now, updated_at=now):
            notify(r.user, 'Reservation auto-rejected',
                   f'You did not arrive within {NO_SHOW_MINUTES} minutes of the start time, so your reservation for '
                   f'{describe(r)} was automatically rejected and the room was released.', N.Type.REJECTED)
            notify_admins('No-show', f'{r.user.display_name} did not arrive for {describe(r)}. '
                                     f'The reservation was auto-rejected.', N.Type.INFO)
            log_activity(r.user, 'reservation_no_show', f'Auto-rejected #{r.pk}: no arrival')
            count += 1
    return count


def send_checkout_warnings(force=False):
    """Warn people who have arrived that their time ends in 20 minutes or less (once per reservation).
    Called by the live-update poll (throttled to every 10 seconds) and by the send_reminders command."""
    if not force and not cache.add('checkout-warning-lock', 1, 10):
        return 0
    now = timezone.localtime()
    sent = 0
    qs = Reservation.objects.filter(
        status__in=[S.APPROVED, S.COMPLETED], reservation_date=now.date(), checked_in_at__isnull=False,
        checked_out_at__isnull=True, checkout_warning_sent=False).select_related('classroom', 'user')
    for r in qs:
        left = r.end_dt - now
        if timedelta(0) < left <= timedelta(minutes=CHECKOUT_WARNING_MINUTES):
            # claim it atomically so two browsers polling at once cannot send it twice
            if Reservation.objects.filter(pk=r.pk, checkout_warning_sent=False).update(checkout_warning_sent=True):
                mins = max(1, -(-int(left.total_seconds()) // 60))
                notify(r.user, 'Almost time to exit',
                       f'Your reservation for {describe(r)} ends at {r.end_time:%I:%M %p} (about {mins} min left). '
                       f'Please wrap up and press Exit.', N.Type.REMINDER)
                sent += 1
    return sent