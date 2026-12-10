from collections import Counter
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from accounts.decorators import admin_required, member_required
from classrooms.models import Classroom
from notifications.models import ActivityLog
from reservations.models import Reservation
from reservations.views import _popup

R = Reservation.Status


@login_required
def home(request):
    return redirect('dashboard:admin' if request.user.is_admin_role else 'dashboard:user')


@member_required
def user_dashboard(request):
    Reservation.objects.sync_completed()
    mine = Reservation.objects.filter(user=request.user)
    now = timezone.localtime()
    upcoming = mine.filter(status__in=[R.APPROVED, R.PENDING]).filter(
        Q(reservation_date__gt=now.date()) | Q(reservation_date=now.date(), start_time__gt=now.time()))
    ctx = {
        'total': mine.count(),
        'upcoming_count': upcoming.count(),
        # Ongoing = the person has pressed Arrive and not exited yet (a booking nobody arrived for is not ongoing)
        'ongoing': mine.filter(status=R.APPROVED, reservation_date=now.date(),
                               start_time__lte=now.time(), end_time__gt=now.time(),
                               checked_in_at__isnull=False, checked_out_at__isnull=True).count(),
        'cancelled': mine.filter(status=R.CANCELLED).count(),
        'upcoming': upcoming.select_related('classroom').order_by('reservation_date', 'start_time')[:5],
    }
    # Quick Actions: re-open the Arrive / Exit card whenever it applies (no need to hunt for the button)
    today_res = mine.filter(status=R.APPROVED, reservation_date=now.date()).select_related('classroom')
    cards = []
    for r in today_res:
        if r.can_check_in:
            p = _popup(r); p['kind'] = 'ready'; cards.append(p)
        elif r.can_check_out:
            p = _popup(r); p['kind'] = 'exit'; cards.append(p)
    ctx['quick_cards'] = cards
    return render(request, 'member/dashboard.html', ctx)


@member_required
def calendar_events(request):
    try:
        first = date(int(request.GET['year']), int(request.GET['month']), 1)
    except (KeyError, ValueError):
        return JsonResponse({'error': 'Invalid month'}, status=400)
    last = (first + timedelta(days=32)).replace(day=1)
    qs = Reservation.objects.filter(user=request.user, reservation_date__gte=first,
                                    reservation_date__lt=last).select_related('classroom')
    data = {}
    for r in qs:
        data.setdefault(r.reservation_date.isoformat(), []).append(
            {'status': r.status, 'label': f'Room {r.classroom.room_number} {r.start_time:%I:%M %p} ({r.get_status_display()})'})
    return JsonResponse(data)


@admin_required
def admin_dashboard(request):
    Reservation.objects.sync_completed()
    User = get_user_model()
    ctx = {
        'total_rooms': Classroom.objects.count(),
        'total_reservations': Reservation.objects.count(),
        'total_users': User.objects.count(),
        'pending': Reservation.objects.filter(status=R.PENDING).count(),
        'recent': Reservation.objects.select_related('classroom', 'user').order_by('-created_at')[:6],
        'activities': ActivityLog.objects.select_related('user')[:8],
    }
    return render(request, 'admin_portal/dashboard.html', ctx)


@admin_required
def chart_data(request):
    key = request.GET.get('range', 'daily')
    today = timezone.localdate()
    if key == 'weekly':
        monday = today - timedelta(days=today.weekday())
        buckets = [monday - timedelta(weeks=i) for i in range(7, -1, -1)]
        keyf = lambda d: d - timedelta(days=d.weekday())
        label = lambda b: 'Wk ' + b.strftime('%b %d')
    elif key == 'monthly':
        buckets = []
        for i in range(11, -1, -1):
            m, y = today.month - i, today.year
            while m <= 0:
                m += 12; y -= 1
            buckets.append(date(y, m, 1))
        keyf = lambda d: d.replace(day=1)
        label = lambda b: b.strftime('%b %Y')
    elif key == 'yearly':
        buckets = [date(today.year - i, 1, 1) for i in range(4, -1, -1)]
        keyf = lambda d: d.replace(month=1, day=1)
        label = lambda b: str(b.year)
    else:
        buckets = [today - timedelta(days=i) for i in range(13, -1, -1)]
        keyf = lambda d: d
        label = lambda b: b.strftime('%b %d')
    dates = Reservation.objects.filter(reservation_date__gte=buckets[0]).values_list('reservation_date', flat=True)
    counts = Counter(keyf(d) for d in dates)
    return JsonResponse({'labels': [label(b) for b in buckets], 'values': [counts.get(b, 0) for b in buckets]})