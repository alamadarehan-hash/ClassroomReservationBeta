from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    PasswordResetForm,
    SetPasswordForm,
    UserCreationForm
)

from .models import User
from .permissions import can_change_privileges
from .utils import validate_upload_size


class BootstrapMixin:

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for f in self.fields.values():
            w = f.widget

            if isinstance(w, forms.CheckboxSelectMultiple):
                continue

            cls = 'form-check-input' if isinstance(w, forms.CheckboxInput) else \
                  'form-select' if isinstance(w, forms.Select) else 'form-control'

            w.attrs['class'] = f"{w.attrs.get('class', '')} {cls}".strip()


class LoginForm(AuthenticationForm):

    username = forms.CharField(
        widget=forms.TextInput(
            attrs={
                'autofocus': True,
                'class': 'form-control line-input',
                'placeholder': ' ',
                'id': 'id_username'
            }
        )
    )

    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'class': 'form-control line-input',
                'placeholder': ' ',
                'id': 'id_password'
            }
        )
    )

    remember_me = forms.BooleanField(required=False)

    error_messages = {
        'invalid_login': 'Incorrect username/email or password.',
        'inactive': 'This account has been deactivated. Please contact the administrator.',
    }


class StyledPasswordChangeForm(BootstrapMixin, PasswordChangeForm):
    pass


class StyledPasswordResetForm(BootstrapMixin, PasswordResetForm):
    def get_users(self, email):
        # Administrator passwords are never reset from the website; they are changed from the terminal.
        return (u for u in super().get_users(email) if getattr(u, 'role', '') != 'admin')


class StyledSetPasswordForm(BootstrapMixin, SetPasswordForm):
    pass


class ProfileForm(BootstrapMixin, forms.ModelForm):

    LOCKED = ('email', 'student_or_employee_id', 'department')

    class Meta:
        model = User
        fields = (
            'first_name',
            'last_name',
            'email',
            'student_or_employee_id',
            'department',
            'profile_picture'
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Students and faculty see these fields but cannot edit them.
        # disabled=True makes Django ignore any posted value, so editing the
        # HTML in the browser does nothing.
        if not self.instance.is_admin_role:
            for name in self.LOCKED:
                self.fields[name].disabled = True
                self.fields[name].help_text = 'Only an administrator can change this.'

    def clean_profile_picture(self):
        return validate_upload_size(self.cleaned_data.get('profile_picture'), 2)


class AdminUserCreateForm(BootstrapMixin, UserCreationForm):

    class Meta(UserCreationForm.Meta):
        model = User
        fields = (
            'username',
            'email',
            'first_name',
            'last_name',
            'role',
            'department',
            'student_or_employee_id'
        )

    def __init__(self, *args, actor=None, **kwargs):
        self.actor = actor
        super().__init__(*args, **kwargs)

    def clean_role(self):
        role = self.cleaned_data['role']

        if role == User.Role.ADMIN and not (self.actor and self.actor.is_superuser):
            raise forms.ValidationError('Only a superuser can create administrator accounts.')

        return role


class AdminUserEditForm(BootstrapMixin, forms.ModelForm):

    class Meta:
        model = User
        fields = (
            'username',
            'email',
            'first_name',
            'last_name',
            'role',
            'department',
            'student_or_employee_id',
            'is_active'
        )

        labels = {'is_active': 'Account is active'}

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor

        if not can_change_privileges(actor, self.instance):
            self.fields['role'].disabled = True        # disabled = posted values are ignored
            self.fields['is_active'].disabled = True

    def clean_role(self):
        role = self.cleaned_data['role']

        if role == User.Role.ADMIN and self.instance.role != User.Role.ADMIN and not self.actor.is_superuser:
            raise forms.ValidationError('Only a superuser can promote a user to administrator.')

        return role