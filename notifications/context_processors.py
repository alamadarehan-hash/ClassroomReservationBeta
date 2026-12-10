from reservations.models import REJECTION_REASONS
from .models import Notification


def notifications(request):
    if request.user.is_authenticated:
        qs = Notification.objects.filter(user=request.user)
        return {'unread_count': qs.filter(is_read=False).count(), 'recent_notifications': qs[:6],
                'reject_reasons': REJECTION_REASONS}
    return {}