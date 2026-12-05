from django.contrib.auth import get_user_model
from .models import ActivityLog, Notification


def notify(user, title, message, ntype=Notification.Type.INFO):
    return Notification.objects.create(user=user, title=title, message=message, notification_type=ntype)


def notify_admins(title, message, ntype=Notification.Type.NEW_REQUEST):
    User = get_user_model()
    Notification.objects.bulk_create([
        Notification(user=a, title=title, message=message, notification_type=ntype)
        for a in User.objects.filter(role='admin', is_active=True)])


def log_activity(user, action, description):
    ActivityLog.objects.create(user=user if getattr(user, 'is_authenticated', False) else None,
                               action=action, description=description)