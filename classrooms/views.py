from django.contrib import messages
from django.db.models import Count, ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from datetime import time

from accounts.decorators import admin_required, member_required
from accounts.utils import paginate, safe_date
from notifications.services import log_activity
from reservations.models import Reservation
from django.utils.dateparse import parse_time
from .forms import ClassroomForm
from .models import Classroom, Facility


@member_required
def browse(request):
    qs = Classroom.objects.filter(status=Classroom.Status.AVAILABLE).prefetch_related('facilities')
    g = request.GET
    q, building, rtype = g.get('q', '').strip(), g.get('building', ''), g.get('type', '')
    if q:
        qs = qs.filter(room_number__icontains=q)
    if building:
        qs = qs.filter(building=building)
    if rtype in Classroom.RoomType.values:
        qs = qs.filter(room_type=rtype)
    if g.get('capacity', '').isdigit():
        qs = qs.filter(capacity__gte=int(g['capacity']))
    selected = [int(x) for x in g.getlist('facility') if x.isdigit()]
    for fid in selected:                      # room must have ALL selected facilities
        qs = qs.filter(facilities__pk=fid)
    day = safe_date(g.get('date'))
    if day:                                    # availability filter
        start = parse_time(g.get('from') or '') or time.min
        end = parse_time(g.get('to') or '') or time.max
        busy = Reservation.objects.filter(
            reservation_date=day, status__in=['pending', 'approved'],
            start_time__lt=end, end_time__gt=start).values('classroom')
        qs = qs.exclude(pk__in=busy)
    page, qs_str = paginate(request, qs.distinct(), 8)
    return render(request, 'member/browse_rooms.html', {
        'page': page, 'qs': qs_str, 'f': g,
        'buildings': Classroom.objects.order_by().values_list('building', flat=True).distinct(),
        'types': Classroom.RoomType.choices, 'facilities': Facility.objects.all(), 'selected': selected})


@member_required
def room_info(request, pk):
    r = get_object_or_404(Classroom, pk=pk)
    return JsonResponse({
        'id': r.pk, 'label': str(r), 'room_number': r.room_number, 'building': r.building,
        'type': r.get_room_type_display(), 'capacity': r.capacity, 'status': r.get_status_display(),
        'description': r.description, 'facilities': [f.name for f in r.facilities.all()],
        'image': r.room_image.url if r.room_image else ''})


# ---------- Administrator ----------
@admin_required
def manage(request):
    qs = Classroom.objects.prefetch_related('facilities')
    g = request.GET
    q = g.get('q', '').strip()
    if q:
        qs = qs.filter(Q(room_number__icontains=q) | Q(building__icontains=q))
    if g.get('building'):
        qs = qs.filter(building=g['building'])
    if g.get('type') in Classroom.RoomType.values:
        qs = qs.filter(room_type=g['type'])
    if g.get('status') in Classroom.Status.values:
        qs = qs.filter(status=g['status'])
    now = timezone.localtime()
    occupied = Reservation.objects.filter(
        status='approved', reservation_date=now.date(),
        start_time__lte=now.time(), end_time__gt=now.time()).values('classroom').distinct().count()
    stats = Classroom.objects.aggregate(
        total=Count('id'), available=Count('id', filter=Q(status='available')),
        maintenance=Count('id', filter=Q(status='maintenance')))
    stats['occupied'] = occupied
    page, qs_str = paginate(request, qs, 10)
    return render(request, 'admin_portal/rooms.html', {
        'page': page, 'qs': qs_str, 'stats': stats, 'f': g,
        'buildings': Classroom.objects.order_by().values_list('building', flat=True).distinct(),
        'types': Classroom.RoomType.choices, 'statuses': Classroom.Status.choices})


@admin_required
def room_form(request, pk=None):
    room = get_object_or_404(Classroom, pk=pk) if pk else None
    form = ClassroomForm(request.POST or None, request.FILES or None, instance=room)
    if request.method == 'POST' and form.is_valid():
        room = form.save()
        log_activity(request.user, 'room_saved', f'{"Updated" if pk else "Added"} {room}')
        messages.success(request, f'{room} saved.')
        return redirect('classrooms:manage')
    return render(request, 'admin_portal/room_form.html', {'form': form, 'room': room})


@admin_required
@require_POST
def room_delete(request, pk):
    room = get_object_or_404(Classroom, pk=pk)
    if room.reservations.exists():          # protect historical reservation records
        messages.error(request, f'{room} has reservation history and cannot be deleted. Set it to Unavailable instead.')
    else:
        try:
            label = str(room); room.delete()
            log_activity(request.user, 'room_deleted', f'Deleted {label}')
            messages.success(request, f'{label} deleted.')
        except ProtectedError:
            messages.error(request, 'This room is still referenced and cannot be deleted.')
    return redirect('classrooms:manage')