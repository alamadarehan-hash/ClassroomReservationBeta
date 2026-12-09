import csv

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time
from django.views.decorators.http import require_POST
from accounts.decorators import admin_required, member_required, role_required
from accounts.utils import paginate, safe_date, safe_next
from classrooms.models import Classroom, room_types_for
from notifications.models import Notification as N
from notifications.services import log_activity, notify
from . import services
from .emails import send_approval_email
from .forms import AdminReservationForm, ReservationForm
from .models import Reservation
from .receipts import (build_receipt_pdf, check_receipt, qr_png_bytes, qr_svg_uri, read_token, receipt_filename,
                       receipt_number, verify_token)

S = Reservation.Status


def filter_reservations(request, qs):
    g = request.GET
    q = g.get('q', '').strip()
    if q:
        cond = (Q(classroom__room_number__icontains=q) | Q(classroom__building__name__icontains=q) |
                Q(purpose__icontains=q) | Q(user__username__icontains=q) |
                Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q))
        if q.isdigit():
            cond |= Q(pk=int(q))
        qs = qs.filter(cond)
    if g.get('status') in S.values:
        qs = qs.filter(status=g['status'])
    if safe_date(g.get('from')):
        qs = qs.filter(reservation_date__gte=safe_date(g['from']))
    if safe_date(g.get('to')):
        qs = qs.filter(reservation_date__lte=safe_date(g['to']))
    return qs


# ---------- Students / Faculty ----------
@member_required
def reserve(request):
    initial = {}
    allowed = room_types_for(request.user)
    instant = request.user.role == 'faculty'          # faculty bookings are confirmed immediately
    room_id = request.GET.get('room', '')
    room = Classroom.objects.filter(pk=room_id, status='available').first() if room_id.isdigit() else None
    if room and allowed and room.room_type not in allowed:
        room = None
    if room:
        initial['classroom'], initial['building'] = room.pk, room.building_id
    form = ReservationForm(request.POST or None, initial=initial, user=request.user)
    if request.method == 'POST' and form.is_valid():
        try:
            res = services.create_reservation(form, request.user)
            if res.status == S.APPROVED:
                sent = send_approval_email(res, _verify_url(request, res))
                messages.success(request, f'Reservation #{res.pk} confirmed. No approval needed.'
                                          + (' A confirmation email with your receipt was sent.' if sent else ''))
            else:
                messages.success(request, f'Reservation #{res.pk} submitted. It is now pending approval.')
            return redirect('reservations:mine')
        except ValidationError as e:
            form.add_error(None, e)
    labels = [l for v, l in Classroom.RoomType.choices if allowed and v in allowed]
    return render(request, 'member/reserve.html', {'form': form, 'instant': instant, 'allowed_labels': labels})


@member_required
def my_reservations(request):
    Reservation.objects.sync_completed()
    # FIX: only show reservations made by the logged-in user
    qs = filter_reservations(
        request,
        Reservation.objects.filter(user=request.user).select_related('classroom', 'user', 'reviewed_by')
    ).order_by('pk')
    page, qs_str = paginate(request, qs, 10)
    return render(request, 'member/my_reservations.html', {
        'page': page, 'qs': qs_str, 'f': request.GET, 'statuses': S.choices})


def _receipt_reservation(request, pk):
    """The owner or an administrator may open a receipt, and only once it is approved. Otherwise 404."""
    res = get_object_or_404(Reservation.objects.select_related('user', 'classroom__building', 'reviewed_by'), pk=pk)
    if (res.user_id != request.user.pk and not request.user.is_admin_role) or not res.has_receipt:
        raise Http404
    return res


def _verify_url(request, res):
    return request.build_absolute_uri(reverse('reservations:verify', args=[verify_token(res)]))


@role_required('student', 'faculty', 'admin')
def receipt(request, pk):
    res = _receipt_reservation(request, pk)
    url = _verify_url(request, res)
    return render(request, 'member/receipt.html', {
        'r': res, 'receipt_no': receipt_number(res), 'qr': qr_svg_uri(url), 'verify_url': url,
        'qr_code': verify_token(res)})


@role_required('student', 'faculty', 'admin')
def receipt_pdf(request, pk):
    res = _receipt_reservation(request, pk)
    response = HttpResponse(build_receipt_pdf(res, _verify_url(request, res)), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{receipt_filename(res)}"'
    return response


@role_required('student', 'faculty', 'admin')
def receipt_qr(request, pk):
    """Download the receipt's verification QR code as a PNG image."""
    res = _receipt_reservation(request, pk)
    response = HttpResponse(qr_png_bytes(_verify_url(request, res)), content_type='image/png')
    response['Content-Disposition'] = f'attachment; filename="{receipt_number(res)}-QR.png"'
    return response


@role_required('student', 'faculty', 'admin')
def scan(request):
    """Camera / image / pasted-link scanner. Everything it reads is sent on to the verify page."""
    return render(request, 'member/qr_scan.html')


@role_required('student', 'faculty', 'admin')
def verify(request, token):
    """Check a receipt QR against the live reservation. Open to any signed-in user; details are limited."""
    res_id = read_token(token)
    res = (Reservation.objects.select_related('user', 'classroom__building', 'reviewed_by')
           .filter(pk=res_id).first()) if res_id else None
    if not res:
        return render(request, 'member/verify_receipt.html', {
            'found': False, 'ok': False, 'headline': 'Not a valid receipt',
            'detail': 'This code was not issued by this system, or it was altered.'})
    ok, headline, detail, timing = check_receipt(res)
    is_owner = res.user_id == request.user.pk
    return render(request, 'member/verify_receipt.html', {
        'found': True, 'r': res, 'ok': ok, 'headline': headline, 'detail': detail, 'timing': timing,
        'receipt_no': receipt_number(res), 'full': is_owner or request.user.is_admin_role, 'is_owner': is_owner})


@member_required
@require_POST
def cancel(request, pk):
    res = get_object_or_404(Reservation, pk=pk, user=request.user)      # other users' IDs -> 404
    try:
        services.cancel_reservation(res, request.user)
        messages.success(request, 'Reservation cancelled.')
    except ValidationError as e:
        messages.error(request, ' '.join(e.messages))
    return redirect('reservations:mine')


@member_required
def check_availability(request):
    """AJAX helper. The same backend validator used on submit."""
    g = request.GET
    try:
        room = Classroom.objects.get(pk=int(g['room']))
        d, s, e = parse_date(g.get('date', '')), parse_time(g.get('start', '')), parse_time(g.get('end', ''))
        n = int(g.get('participants') or 1)
        if not (d and s and e):
            raise ValueError
    except (KeyError, ValueError, Classroom.DoesNotExist):
        return JsonResponse({'available': None, 'message': ''})
    try:
            services.validate_slot(classroom=room, date=d, start=s, end=e, participants=n, user=request.user)
    except ValidationError as err:
        return JsonResponse({'available': False, 'message': ' '.join(err.messages)})
    return JsonResponse({'available': True, 'message': 'This time slot is available. You can submit your request.'})


# ---------- Administrator ----------
@admin_required
def manage(request):
    Reservation.objects.sync_completed()
    qs = filter_reservations(request, Reservation.objects.select_related('classroom', 'user', 'reviewed_by'))
    stats = Reservation.objects.aggregate(total=Count('id'), pending=Count('id', filter=Q(status='pending')),
                                          approved=Count('id', filter=Q(status='approved')))
    stats['unavailable_rooms'] = Classroom.objects.exclude(status='available').count()
    page, qs_str = paginate(request, qs, 10)
    return render(request, 'admin_portal/reservations.html', {
        'page': page, 'qs': qs_str, 'f': request.GET, 'stats': stats,
        'tabs': [('', 'All Reservations')] + list(S.choices)})


@admin_required
@require_POST
def approve(request, pk):
    get_object_or_404(Reservation, pk=pk)
    try:
        res = services.approve_reservation(pk, request.user)
        sent = send_approval_email(res, _verify_url(request, res))
        if sent:
            messages.success(request, f'Reservation #{pk} approved. A confirmation email was sent to {res.user.email}.')
        elif not res.user.email_verified:
            messages.warning(request, f'Reservation #{pk} approved. No email was sent because {res.user.email} has not been verified yet.')
        else:
            messages.warning(request, f'Reservation #{pk} approved, but the confirmation email could not be sent.')
    except ValidationError as e:
        messages.error(request, ' '.join(e.messages))
    return redirect(safe_next(request, 'reservations:manage'))


@admin_required
@require_POST
def reject(request, pk):
    get_object_or_404(Reservation, pk=pk)
    reason = request.POST.get('reason', '').strip()
    if len(reason) < 5:
        messages.error(request, 'A rejection reason (at least 5 characters) is required.')
    else:
        try:
            services.reject_reservation(pk, request.user, reason)
            messages.success(request, f'Reservation #{pk} rejected.')
        except ValidationError as e:
            messages.error(request, ' '.join(e.messages))
    return redirect(safe_next(request, 'reservations:manage'))


@admin_required
def edit(request, pk):
    res = get_object_or_404(Reservation.objects.select_related('user', 'classroom'), pk=pk)
    form = AdminReservationForm(request.POST or None, instance=res)
    if request.method == 'POST' and form.is_valid():
        form.save()
        notify(res.user, 'Reservation updated', f'An administrator updated your reservation: {services.describe(res)} ({res.get_status_display()}).', N.Type.INFO)
        log_activity(request.user, 'reservation_edited', f'Edited #{res.pk}')
        messages.success(request, 'Reservation updated.')
        return redirect('reservations:manage')
    return render(request, 'admin_portal/reservation_form.html', {'form': form, 'res': res})


@admin_required
@require_POST
def delete(request, pk):
    res = get_object_or_404(Reservation, pk=pk)
    if res.status not in (S.PENDING, S.REJECTED):       # approved, completed and cancelled are kept as records
        messages.error(request, 'Only pending or rejected reservations can be deleted. '
                                'Approved, completed and cancelled reservations are kept as records.')
    else:
        log_activity(request.user, 'reservation_deleted', f'Deleted #{res.pk} ({res.get_status_display()})')
        res.delete()
        messages.success(request, 'Reservation deleted.')
    return redirect(safe_next(request, 'reservations:manage'))


def _safe_cell(v):
    v = str(v)
    return "'" + v if v[:1] in '=+-@' else v          # prevent CSV/Excel formula injection


@admin_required
def export_csv(request):
    qs = filter_reservations(request, Reservation.objects.select_related('classroom', 'user')).order_by('pk')
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = 'attachment; filename="reservations.csv"'
    w = csv.writer(resp)
    w.writerow(['ID', 'Room', 'Building', 'Requested by', 'Role', 'Purpose', 'Date', 'Start', 'End', 'Participants', 'Status'])
    for r in qs:
        w.writerow([r.pk, r.classroom.room_number, _safe_cell(r.classroom.building), _safe_cell(r.user.display_name),
                    r.user.get_role_display(), _safe_cell(r.purpose), r.reservation_date, r.start_time, r.end_time,
                    r.participants, r.get_status_display()])
    return resp