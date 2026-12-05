from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from accounts.utils import paginate
from .models import Notification


@login_required
def notification_list(request):
    page, qs = paginate(request, Notification.objects.filter(user=request.user), 15)
    return render(request, 'notifications/list.html', {'page': page, 'qs': qs})


@login_required
@require_POST
def mark_read(request, pk):
    Notification.objects.filter(pk=pk, user=request.user).update(is_read=True)   # ownership enforced
    return JsonResponse({'ok': True})


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return redirect(request.META.get('HTTP_REFERER') or 'notifications:list')