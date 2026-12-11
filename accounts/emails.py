import logging

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.utils.html import escape


log = logging.getLogger(__name__)

SALT = 'email-verification'
MAX_AGE = 60 * 60 * 24 * 3          # a verification link works for 3 days


def make_verification_token(user):
    # The address is part of the token, so changing the email later makes old links useless.
    return signing.dumps({'u': user.pk, 'e': user.email}, salt=SALT)


def read_verification_token(token):
    """Return (user, problem). `problem` is None, 'expired' or 'invalid'."""
    from .models import User

    try:
        data = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.SignatureExpired:
        return None, 'expired'
    except signing.BadSignature:
        return None, 'invalid'

    user = User.objects.filter(
        pk=data.get('u'),
        email=data.get('e'),
        is_active=True
    ).first()

    return (user, None) if user else (None, 'invalid')


def send_verification_email(request, user):
    """Send the 'confirm your email' link to the address saved on the account. Never raises."""
    if not user.email:
        return False

    url = request.build_absolute_uri(
        reverse('verify_email', args=[make_verification_token(user)])
    )

    name = user.display_name

    text = (
        f'Hi {name},\n\n'
        f'Please confirm that this is your email address so you can receive reservation '
        f'confirmations and receipts.\n\nConfirm your email: {url}\n\n'
        f'The link is valid for 3 days. If you did not expect this message, you can ignore it.\n\n'
        f'Classroom and Learning Space Reservation System'
    )

    html = f'''<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#1f2937">
  <div style="background:#123B70;color:#fff;padding:18px 22px;border-radius:12px 12px 0 0">
    <div style="font-size:18px;font-weight:bold">Confirm your email</div>
  </div>
  <div style="border:1px solid #dbe3f0;border-top:0;padding:22px;border-radius:0 0 12px 12px">
    <p>Hi {escape(name)},</p>
    <p>Please confirm that <strong>{escape(user.email)}</strong> is your email address, so you can receive
       reservation confirmations and receipts from the Classroom Reservation System.</p>
    <p><a href="{escape(url)}" style="background:#123B70;color:#fff;padding:11px 20px;border-radius:999px;text-decoration:none;font-size:14px">Confirm my email</a></p>
    <p style="font-size:12px;color:#6b7280">This link is valid for 3 days. If you did not expect this message, you can ignore it.</p>
  </div>
</div>'''

    try:
        msg = EmailMultiAlternatives(
            'Confirm your email – Classroom Reservation',
            text,
            settings.DEFAULT_FROM_EMAIL,
            [user.email]
        )

        msg.attach_alternative(html, 'text/html')
        msg.send()

        return True

    except Exception:
        log.exception('Could not send verification email to user #%s', user.pk)
        return False