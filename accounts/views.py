import csv
import io
import time

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponse
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from notifications.services import log_activity
from .decorators import admin_required
from .emails import read_verification_token, send_verification_email
from .forms import (AdminUserCreateForm, AdminUserEditForm, LoginForm, ProfileForm,
                    StyledPasswordChangeForm)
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

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_admin_role:   # admins use the terminal instead
            messages.info(request, 'Administrator passwords are changed from the server terminal, not on the website.')
            return redirect('profile')
        return super().dispatch(request, *args, **kwargs)


@login_required
def profile(request):
    form = ProfileForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        if 'email' in form.changed_data and not request.user.is_admin_role:   # a new address must be confirmed again
            request.user.email_verified = False
            request.user.save(update_fields=['email_verified'])
            send_verification_email(request, request.user)
            messages.success(request, f'Profile updated. We sent a confirmation link to {request.user.email}.')
        else:
            messages.success(request, 'Profile updated.')
        return redirect('profile')
    return render(request, 'accounts/profile.html', {'form': form})


def verify_email(request, token):
    """Opened from the link in the confirmation email. Works whether or not the person is signed in."""
    user, problem = read_verification_token(token)
    if user and not user.email_verified:
        user.email_verified = True
        user.save(update_fields=['email_verified'])
        log_activity(user, 'email_verified', f'{user.username} verified {user.email}')
    return render(request, 'accounts/email_verified.html', {'ok': bool(user), 'problem': problem})


@login_required
@require_POST
def resend_verification(request):
    user = request.user
    if user.email_verified:
        messages.info(request, 'Your email is already verified.')
    elif time.time() - request.session.get('verify_sent_at', 0) < 60:
        messages.warning(request, 'A link was just sent. Please wait a minute before requesting another.')
    elif send_verification_email(request, user):
        request.session['verify_sent_at'] = time.time()
        messages.success(request, f'Confirmation link sent to {user.email}. Check your inbox (and spam folder).')
    else:
        messages.error(request, 'We could not send the email right now. Please try again later.')
    return redirect(safe_next(request, 'profile'))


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
        if u.is_admin_role:                                   # administrators do not need to verify their email
            messages.success(request, f'Account for {u.display_name} created.')
        elif send_verification_email(request, u):
            messages.success(request, f'Account for {u.display_name} created. A confirmation link was sent to {u.email}.')
        else:
            messages.warning(request, f'Account for {u.display_name} created, but the confirmation email could not be sent.')
        return redirect('user_list')
    return render(request, 'admin_portal/user_form.html', {'form': form, 'title': 'Add User'})


@admin_required
def user_edit(request, pk):
    target = get_object_or_404(User, pk=pk)
    form = AdminUserEditForm(request.POST or None, instance=target, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        log_activity(request.user, 'user_updated', f'Updated account {target.username}')
        if 'email' in form.changed_data and not target.is_admin_role:   # a new address must be confirmed again
            target.email_verified = False
            target.save(update_fields=['email_verified'])
            send_verification_email(request, target)
            messages.success(request, f'User updated. A confirmation link was sent to {target.email}.')
        else:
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
def user_send_verification(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target.email_verified:
        messages.info(request, f'{target.display_name}\'s email is already verified.')
    elif send_verification_email(request, target):
        messages.success(request, f'A confirmation link was sent to {target.email}.')
    else:
        messages.error(request, 'The confirmation email could not be sent.')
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


# ---------- Prototype: CSV import / template ----------
CSV_COLUMNS = ['username', 'email', 'first_name', 'last_name', 'role', 'department', 'student_or_employee_id', 'password']


@admin_required
def user_csv_template(request):
    """Downloads a sample CSV so the demo has a correctly formatted file."""
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = 'attachment; filename="users_template.csv"'
    w = csv.writer(resp)
    w.writerow(CSV_COLUMNS)
    w.writerow(['jdelacruz', 'jdelacruz@example.com', 'Juan', 'Dela Cruz', 'student', 'BSIT', '2024-0001', 'Demo12345!'])
    w.writerow(['mreyes', 'mreyes@example.com', 'Maria', 'Reyes', 'faculty', 'College of Engineering', 'EMP-1001', 'Demo12345!'])
    return resp


@admin_required
@require_POST
def user_csv_import(request):
    """Prototype-only bulk import of users from a CSV file."""
    f = request.FILES.get('csv_file')
    if not f:
        messages.error(request, 'Please choose a CSV file to upload.')
        return redirect('user_list')
    if not f.name.lower().endswith('.csv'):
        messages.error(request, 'Only .csv files are accepted.')
        return redirect('user_list')
    if f.size > 2 * 1024 * 1024:
        messages.error(request, 'File too large. Maximum size is 2 MB.')
        return redirect('user_list')
    try:
        text = f.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        messages.error(request, 'Could not read the file. Save it as CSV (UTF-8) and try again.')
        return redirect('user_list')

    reader = csv.DictReader(io.StringIO(text))
    headers = [(h or '').strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in ('username', 'email') if c not in headers]
    if missing:
        messages.error(request, f'Missing required column(s): {", ".join(missing)}.')
        return redirect('user_list')

    created, skipped, errors = 0, 0, []
    for n, raw in enumerate(reader, start=2):               # row 1 is the header
        row = {(k or '').strip().lower(): (v or '').strip() for k, v in raw.items()}
        username, email = row.get('username', ''), row.get('email', '').lower()
        role = (row.get('role') or 'student').lower()
        try:
            if not username or not email:
                raise ValidationError('username and email are required')
            validate_email(email)
            if role not in User.Role.values:
                raise ValidationError(f'invalid role "{role}"')
            if role == User.Role.ADMIN and not request.user.is_superuser:
                raise ValidationError('only a superuser can import administrators')
            if User.objects.filter(Q(username__iexact=username) | Q(email__iexact=email)).exists():
                skipped += 1
                continue
            u = User(username=username, email=email, first_name=row.get('first_name', ''),
                     last_name=row.get('last_name', ''), role=role, department=row.get('department', ''),
                     student_or_employee_id=row.get('student_or_employee_id', ''),
                     email_verified=True)                    # prototype: no verification emails sent
            if row.get('password'):
                u.set_password(row['password'])
            else:
                u.set_unusable_password()
            u.save()
            created += 1
        except ValidationError as e:
            errors.append(f'Row {n}: {"; ".join(e.messages)}')

    log_activity(request.user, 'user_import', f'Imported {created} user(s) from CSV')
    messages.success(request, f'CSV import finished: {created} created, {skipped} skipped (already exist), {len(errors)} with errors.')
    if errors:
        messages.warning(request, ' | '.join(errors[:5]) + (f' ... and {len(errors) - 5} more' if len(errors) > 5 else ''))
    return redirect('user_list')