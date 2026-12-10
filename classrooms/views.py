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
from django.utils.dateparse import parse_date
from accounts.utils import safe_next
from .forms import BuildingRoomForm, BuildingForm, ClassroomForm
from .models import Building, Classroom, Facility, room_types_for


@member_required
def browse(request):
    qs = Classroom.objects.filter(status=Classroom.Status.AVAILABLE).prefetch_related('facilities')
    allowed = room_types_for(request.user)          # students only see the room types they may reserve
    if allowed:
        qs = qs.filter(room_type__in=allowed)
    g = request.GET
    q, building, rtype = g.get('q', '').strip(), g.get('building', ''), g.get('type', '')
    if q:
        qs = qs.filter(room_number__icontains=q)
    if building:
        qs = qs.filter(building__name=building)
    if rtype in Classroom.RoomType.values and (not allowed or rtype in allowed):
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
            reservation_date=day, status__in=['pending', 'approved'], checked_out_at__isnull=True,
            start_time__lt=end, end_time__gt=start).values('classroom')
        qs = qs.exclude(pk__in=busy)
    # Rooms are grouped by building: one labelled, horizontally scrollable row per building.
    # Pagination is by building so a building's row is never split across pages.
    rooms = qs.distinct()
    bqs = Building.objects.filter(pk__in=rooms.values('building')).order_by('name')
    page, qs_str = paginate(request, bqs, 3)
    page_buildings = list(page.object_list)
    page_rooms = list(rooms.filter(building__in=page_buildings).select_related('building').order_by('room_number'))
    _attach_schedule(page_rooms)
    groups = [{'building': b, 'rooms': [r for r in page_rooms if r.building_id == b.pk]} for b in page_buildings]
    return render(request, 'member/browse_rooms.html', {
        'page': page, 'groups': groups, 'qs': qs_str, 'f': g,
        'buildings': Building.objects.values_list('name', flat=True),
        'types': [(v, l) for v, l in Classroom.RoomType.choices if not allowed or v in allowed],
        'facilities': Facility.objects.all(), 'selected': selected})

@member_required
def room_info(request, pk):
    r = get_object_or_404(Classroom, pk=pk)
    return JsonResponse({
        'id': r.pk, 'label': str(r), 'room_number': r.room_number, 'building': r.building.name,
        'type': r.get_room_type_display(), 'capacity': r.capacity, 'status': r.get_status_display(),
        'description': r.description, 'facilities': [f.name for f in r.facilities.all()],
        'image': r.room_image.url if r.room_image else ''})

def _attach_schedule(rooms, limit=3):
    """Give each room `ongoing` (in use right now) and `upcoming` (next bookings) for the browse cards.
    Finished / completed / cancelled / rejected reservations are never shown.
    Pending requests are included because they also hold the slot. No user details are exposed."""
    rooms = list(rooms)
    if not rooms:
        return
    Reservation.objects.sync_completed()                 # approved + already ended  ->  completed
    now = timezone.localtime()
    today, t = now.date(), now.time()
    candidates = Reservation.objects.filter(
        classroom__in=rooms, status__in=['pending', 'approved'], reservation_date__gte=today, checked_out_at__isnull=True,
    ).order_by('reservation_date', 'start_time')
    by_room = {r.pk: [] for r in rooms}
    for res in candidates:
        finished = res.reservation_date == today and res.end_time <= t     # already over today
        if not finished:
            by_room[res.classroom_id].append(res)
    for r in rooms:
        items = by_room[r.pk]
        now_items = [x for x in items if x.reservation_date == today and x.start_time <= t < x.end_time]
        # "In use" only once the person has pressed Arrive; a booking nobody has confirmed yet is just reserved
        r.ongoing = next((x for x in now_items if x.checked_in_at), None)
        r.reserved_now = None if r.ongoing else next(iter(now_items), None)
        rest = [x for x in items if x is not r.ongoing and x is not r.reserved_now]
        r.upcoming = rest[:limit]
        r.upcoming_more = max(len(rest) - limit, 0)


# ---------- Administrator ----------
@admin_required
def manage(request):
    qs = Classroom.objects.prefetch_related('facilities').order_by('pk')
    g = request.GET
    q = g.get('q', '').strip()
    if q:
        qs = qs.filter(Q(room_number__icontains=q) | Q(building__name__icontains=q))
    if g.get('building'):
        qs = qs.filter(building__name=g['building'])
    if g.get('type') in Classroom.RoomType.values:
        qs = qs.filter(room_type=g['type'])
    if g.get('status') in Classroom.Status.values:
        qs = qs.filter(status=g['status'])
    now = timezone.localtime()
    occupied = Reservation.objects.filter(
        status='approved', reservation_date=now.date(),
        start_time__lte=now.time(), end_time__gt=now.time(),
        checked_in_at__isnull=False, checked_out_at__isnull=True).values('classroom').distinct().count()   # only people who pressed Arrive
    stats = Classroom.objects.aggregate(
        total=Count('id'), available=Count('id', filter=Q(status='available')),
        maintenance=Count('id', filter=Q(status='maintenance')))
    stats['occupied'] = occupied
    page, qs_str = paginate(request, qs, 10)
    return render(request, 'admin_portal/rooms.html', {
        'page': page, 'qs': qs_str, 'stats': stats, 'f': g,
        'buildings': Building.objects.values_list('name', flat=True),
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
    return redirect(safe_next(request, 'classrooms:manage'))


# ---------- Building -> rooms picker (reservation page) ----------
def room_states(rooms, day=None, start=None, end=None):
    """Return [(room, state)] where state is available / occupied / maintenance.

    With a date + start + end the rooms are checked against that exact slot (same rule as
    reservations.services.validate_slot); otherwise they are checked against right now."""
    if day and start and end and end > start:
        clash = Reservation.objects.filter(reservation_date=day, status__in=['pending', 'approved'],
                                           checked_out_at__isnull=True, start_time__lt=end, end_time__gt=start)
    else:
        now = timezone.localtime()
        clash = Reservation.objects.filter(reservation_date=now.date(), status__in=['pending', 'approved'],
                                           checked_out_at__isnull=True, start_time__lte=now.time(), end_time__gt=now.time())
    busy = set(clash.values_list('classroom_id', flat=True))
    out = []
    for r in rooms:
        if r.status == Classroom.Status.MAINTENANCE:
            state = 'maintenance'
        elif r.status != Classroom.Status.AVAILABLE or r.pk in busy:
            state = 'occupied'
        else:
            state = 'available'
        out.append((r, state))
    return out


@member_required
def building_rooms(request, pk):
    """AJAX: the rooms of one building and whether each is available, occupied or under maintenance."""
    b = get_object_or_404(Building, pk=pk)
    g = request.GET
    rooms = b.rooms.order_by('room_number')
    allowed = room_types_for(request.user)
    if allowed:
        rooms = rooms.filter(room_type__in=allowed)
    states = room_states(rooms, parse_date(g.get('date') or ''),
                         parse_time(g.get('start') or ''), parse_time(g.get('end') or ''))
    return JsonResponse({'building': b.name, 'rooms': [
        {'id': r.pk, 'number': r.room_number, 'state': state, 'capacity': r.capacity,
         'type': r.get_room_type_display()} for r, state in states]})


# ---------- Administrator: buildings ----------
@admin_required
def buildings(request):
    form = BuildingForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        b = form.save()
        log_activity(request.user, 'building_added', f'Added {b.name}')
        messages.success(request, f'{b.name} added. You can now add its rooms.')
        return redirect('classrooms:building', pk=b.pk)
    items = list(Building.objects.prefetch_related('rooms').annotate(
        room_count=Count('rooms'), free=Count('rooms', filter=Q(rooms__status='available'))))
    for b in items:
        b.cover = next((r for r in b.rooms.all() if r.room_image), None)   # first room that has a photo
        b.previews = [r for r in b.rooms.all()][:5]
    return render(request, 'admin_portal/buildings.html', {
        'buildings': items, 'form': form, 'show_modal': request.method == 'POST'})


@admin_required
def building_detail(request, pk):
    b = get_object_or_404(Building, pk=pk)
    name_form = BuildingForm(instance=b)
    # Clicking a room in the list opens it in the form on the left (?edit=<room id>) so it can be edited there.
    edit_id = request.POST.get('room_id') if request.method == 'POST' else request.GET.get('edit')
    editing = b.rooms.filter(pk=edit_id).first() if str(edit_id or '').isdigit() else None
    room_form_ = BuildingRoomForm(building=b, instance=editing)
    if request.method == 'POST':
        if request.POST.get('action') == 'rename':
            name_form = BuildingForm(request.POST, instance=b)
            if name_form.is_valid():
                old = Building.objects.get(pk=b.pk).name
                b = name_form.save()
                log_activity(request.user, 'building_renamed', f'Renamed {old} to {b.name}')
                messages.success(request, f'Building renamed to {b.name}.')
                return redirect('classrooms:building', pk=b.pk)
        else:
            room_form_ = BuildingRoomForm(request.POST, request.FILES, building=b, instance=editing)
            if room_form_.is_valid():
                room = room_form_.save()
                log_activity(request.user, 'room_saved', f'{"Updated" if editing else "Added"} {room}')
                messages.success(request, f'{room} {"updated" if editing else "added"}.')
                return redirect('classrooms:building', pk=b.pk)
    rooms = b.rooms.prefetch_related('facilities').order_by('room_number')
    return render(request, 'admin_portal/building_detail.html', {
        'b': b, 'rooms': room_states(rooms), 'name_form': name_form, 'room_form': room_form_, 'editing': editing})

@admin_required
@require_POST
def building_delete(request, pk):
    b = get_object_or_404(Building, pk=pk)
    if Reservation.objects.filter(classroom__building=b).exists():     # protect reservation history
        messages.error(request, f'{b.name} has rooms with reservation history and cannot be deleted. '
                                'Set its rooms to Unavailable instead.')
        return redirect('classrooms:buildings')
    name, count = b.name, b.rooms.count()
    try:
        b.rooms.all().delete()
        b.delete()
    except ProtectedError:
        messages.error(request, f'{name} is still referenced and cannot be deleted.')
        return redirect('classrooms:buildings')
    log_activity(request.user, 'building_deleted', f'Deleted {name} ({count} room{"s" if count != 1 else ""})')
    messages.success(request, f'{name} deleted.' if not count else f'{name} and its {count} room{"s" if count != 1 else ""} deleted.')
    return redirect('classrooms:buildings')