from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST
from notifications.services import log_activity
from .decorators import admin_required
from .forms import (AdminUserCreateForm, AdminUserEditForm, LoginForm, ProfileForm, StyledPasswordChangeForm)
from .models import User
from .permissions import can_change_privileges
from .utils import paginate, safe_next


REMEMBER_COOKIE = 'remembered_user'
REMEMBER_SALT = 'login-remember-me'
REMEMBER_AGE = 60 * 60 * 24 * 30          # 30 days


class LoginView(auth_views.LoginView):
    form_class = LoginForm
    template_name = 'authentication/login.html'
    redirect_authenticated_user = True

    def get_initial(self):
        """Pre-fill the username (and tick the box) for someone who used Remember me before."""
        initial = super().get_initial()
        remembered = self.request.get_signed_cookie(REMEMBER_COOKIE, default=None, salt=REMEMBER_SALT)
        if remembered:
            initial.update(username=remembered, remember_me=True)
        return initial

    def form_valid(self, form):
        response = super().form_valid(form)
        if form.cleaned_data.get('remember_me'):
            self.request.session.set_expiry(REMEMBER_AGE)      # stay signed in for 30 days
            response.set_signed_cookie(                         # remember the username (never the password)
                REMEMBER_COOKIE, form.cleaned_data['username'], salt=REMEMBER_SALT, max_age=REMEMBER_AGE,
                httponly=True, samesite='Lax', secure=self.request.is_secure())
        else:
            self.request.session.set_expiry(0)                  # expires when the browser closes
            response.delete_cookie(REMEMBER_COOKIE)
        log_activity(self.request.user, 'login', f'{self.request.user.username} signed in')
        return response

class PasswordChange(SuccessMessageMixin, auth_views.PasswordChangeView):
    form_class = StyledPasswordChangeForm
    template_name = 'accounts/password_change.html'
    success_url = reverse_lazy('profile')
    success_message = 'Your password was changed.'


@login_required
def profile(request):
    form = ProfileForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Profile updated.')
        return redirect('profile')
    return render(request, 'accounts/profile.html', {'form': form})


# ---------- Administrator: user management ----------
@admin_required
def user_list(request):
    qs = User.objects.all()
    q = request.GET.get('q', '').strip()
    role = request.GET.get('role', '')
    status = request.GET.get('status', '')
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) |
                       Q(first_name__icontains=q) | Q(last_name__icontains=q) |
                       Q(department__icontains=q))
    if role in User.Role.values:
        qs = qs.filter(role=role)
    if status in ('active', 'inactive'):
        qs = qs.filter(is_active=(status == 'active'))
    stats = User.objects.aggregate(
        total=Count('id'),
        students=Count('id', filter=Q(role='student')),
        faculty=Count('id', filter=Q(role='faculty')),
        admins=Count('id', filter=Q(role='admin')))
    page, qs_str = paginate(request, qs, 10)
    for u in page:
        u.can_manage = can_change_privileges(request.user, u)
    return render(request, 'admin_portal/users.html', {
        'page': page, 'qs': qs_str, 'stats': stats, 'roles': User.Role.choices,
        'f': {'q': q, 'role': role, 'status': status}})


@admin_required
def user_create(request):
    form = AdminUserCreateForm(request.POST or None, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        u = form.save()
        log_activity(request.user, 'user_created', f'Created account {u.username} ({u.get_role_display()})')
        messages.success(request, f'Account for {u.display_name} created.')
        return redirect('user_list')
    return render(request, 'admin_portal/user_form.html', {'form': form, 'title': 'Add User'})


@admin_required
def user_edit(request, pk):
    target = get_object_or_404(User, pk=pk)
    form = AdminUserEditForm(request.POST or None, instance=target, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        log_activity(request.user, 'user_updated', f'Updated account {target.username}')
        messages.success(request, 'User updated.')
        return redirect('user_list')
    return render(request, 'admin_portal/user_form.html', {
        'form': form, 'title': f'Edit {target.display_name}', 'target': target})


@admin_required
@require_POST
def user_toggle(request, pk):
    target = get_object_or_404(User, pk=pk)
    if not can_change_privileges(request.user, target):
        messages.error(request, 'You are not allowed to change this account\'s status.')
    else:
        target.is_active = not target.is_active
        target.save(update_fields=['is_active'])
        word = 'activated' if target.is_active else 'deactivated'
        log_activity(request.user, 'user_status', f'{word.title()} account {target.username}')
        messages.success(request, f'{target.display_name} was {word}.')
    return redirect(safe_next(request, 'user_list'))


@admin_required
@require_POST
def user_reset_password(request, pk):
    """Sends the user a secure one-time reset link; the admin never sees a password."""
    target = get_object_or_404(User, pk=pk)
    if not can_change_privileges(request.user, target) or not target.is_active:
        messages.error(request, 'Password reset is not available for this account.')
    else:
        form = PasswordResetForm({'email': target.email})
        if form.is_valid():
            form.save(request=request, use_https=request.is_secure())
            log_activity(request.user, 'password_reset', f'Sent password reset link to {target.username}')
            messages.success(request, f'A password reset link was emailed to {target.email}.')
    return redirect(safe_next(request, 'user_list'))