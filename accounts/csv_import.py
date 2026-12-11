"""Prototype: the 'Upload CSV' button on the Add User page.

CSV columns: student_id, first_name, last_name, email, department (optional).
Every row becomes a student account whose password is DEFAULT_PASSWORD.
"""
import csv
import io

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from .decorators import admin_required
from .models import User


DEFAULT_PASSWORD = '12345678'
REQUIRED = {'student_id', 'first_name', 'last_name', 'email'}


@admin_required
@require_POST
def import_users_csv(request):
    upload = request.FILES.get('file')

    if not upload or not upload.name.lower().endswith('.csv'):
        messages.error(request, 'Please choose a .csv file.')
        return redirect('user_create')

    text = upload.read().decode('utf-8-sig', errors='replace')        # utf-8-sig removes Excel's BOM
    first_line = text.splitlines()[0] if text.strip() else ''

    reader = csv.DictReader(
        io.StringIO(text),
        delimiter=max(',;\t', key=first_line.count)
    )

    reader.fieldnames = [
        (h or '').strip().lower().replace(' ', '_')
        for h in (reader.fieldnames or [])
    ]

    missing = REQUIRED - set(reader.fieldnames)

    if missing:
        messages.error(
            request,
            'The first row must have these headings: student_id, first_name, '
            'last_name, email (department is optional). Missing: '
            + ', '.join(sorted(missing)) + '.'
        )
        return redirect('user_create')

    created, skipped = 0, []

    for number, row in enumerate(reader, start=2):                    # row 1 is the heading
        get = lambda key: (row.get(key) or '').strip()

        sid, first, last, email = (
            get('student_id'),
            get('first_name'),
            get('last_name'),
            get('email').lower()
        )

        if not any(row.values()):
            continue                                                  # blank line

        if not (sid and first and last and email):
            skipped.append(f'row {number}: missing data')
            continue

        try:
            validate_email(email)
        except ValidationError:
            skipped.append(f'row {number}: invalid email')
            continue

        if User.objects.filter(
            Q(username__iexact=sid) | Q(email__iexact=email)
        ).exists():
            skipped.append(f'row {number}: {sid} already has an account')
            continue

        User.objects.create_user(
            username=sid,
            email=email,
            password=DEFAULT_PASSWORD,
            first_name=first,
            last_name=last,
            role=User.Role.STUDENT,
            department=get('department'),
            student_or_employee_id=sid,
            email_verified=True)                                      # prototype: no verification email needed

        created += 1

    if created:
        messages.success(
            request,
            f'{created} student account{"s" if created != 1 else ""} created. '
            f'Default password: {DEFAULT_PASSWORD}'
        )

    if skipped:
        shown = '; '.join(skipped[:5]) + (
            f' ... and {len(skipped) - 5} more' if len(skipped) > 5 else ''
        )

        messages.warning(
            request,
            f'{len(skipped)} row{"s" if len(skipped) != 1 else ""} skipped - {shown}'
        )

    if not created and not skipped:
        messages.warning(request, 'The file had no student rows.')

    return redirect('user_list' if created else 'user_create')