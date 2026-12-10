# reservations/management/commands/send_reminders.py
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone

from notifications.models import Notification as N
from notifications.services import notify
from reservations.models import Reservation
from reservations.services import auto_reject_no_shows, describe, send_checkout_warnings


class Command(BaseCommand):
    help = 'Mark finished reservations as completed and remind users of reservations in the next 24 hours.'

    def handle(self, *args, **options):
        Reservation.objects.sync_completed()
        now = timezone.localtime()
        horizon = now + timedelta(hours=24)
        qs = Reservation.objects.filter(status='approved', reminder_sent=False,
                                        reservation_date__range=(now.date(), horizon.date())).select_related('classroom', 'user')
        sent = 0
        for r in qs:
            if now <= r.start_dt <= horizon:
                notify(r.user, 'Upcoming reservation', f'Reminder: {describe(r)} starts soon.', N.Type.REMINDER)
                r.reminder_sent = True
                r.save(update_fields=['reminder_sent'])
                sent += 1
        warned = send_checkout_warnings(force=True)
        rejected = auto_reject_no_shows(force=True)
        self.stdout.write(self.style.SUCCESS(f'{sent} reminder(s) sent, {warned} exit warning(s) sent, {rejected} no-show(s) auto-rejected.'))