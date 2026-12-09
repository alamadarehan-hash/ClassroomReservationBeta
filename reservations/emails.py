import email.message
import email.policy
import email.utils
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils.html import escape

from .receipts import build_receipt_pdf, qr_png_bytes, receipt_filename, receipt_number, verify_token

log = logging.getLogger(__name__)


class ReceiptEmail(EmailMultiAlternatives):
    """Approval email: text + HTML (with the QR image embedded inline) + the PDF receipt attached.

    Builds the MIME structure itself so it works on every Django version (Django 6 removed
    `mixed_subtype`, which the old code used to get the inline image):

        multipart/mixed
        +-- multipart/alternative
        |   +-- text/plain
        |   +-- multipart/related
        |       +-- text/html
        |       +-- image/png   (Content-ID: receipt-qr)
        +-- application/pdf
    """

    def __init__(self, *args, qr_png, pdf_bytes, pdf_name, **kwargs):
        super().__init__(*args, **kwargs)
        self._qr_png, self._pdf_bytes, self._pdf_name = qr_png, pdf_bytes, pdf_name

    def message(self, *args, **kwargs):
        policy = kwargs.get('policy', email.policy.default)
        html = self.alternatives[0][0] if self.alternatives else ''
        html = getattr(html, 'content', html)                  # newer Django wraps alternatives
        msg = email.message.EmailMessage(policy=policy)
        msg.set_content(self.body)
        msg.add_alternative(html, subtype='html')
        msg.get_payload()[1].add_related(self._qr_png, 'image', 'png', cid='<receipt-qr>',
                                         filename='receipt-qr.png')
        msg.add_attachment(self._pdf_bytes, maintype='application', subtype='pdf', filename=self._pdf_name)

        msg['Subject'] = str(self.subject)
        msg['From'] = self.from_email
        msg['To'] = ', '.join(self.to)
        msg['Date'] = email.utils.formatdate(localtime=True)
        msg['Message-ID'] = email.utils.make_msgid()
        return msg


def send_approval_email(res, verify_url):
    """Email the requester that their reservation was approved, with the PDF receipt attached.

    Never raises: a mail problem must not undo an approval. Returns True if the email was handed off.
    """
    user = res.user
    if not user.email or not user.email_verified:      # only ever write to an address the owner has confirmed
        return False
    room = f'Room {res.classroom.room_number}, {res.classroom.building}'
    when = f'{res.reservation_date:%A, %B %d, %Y} · {res.start_time:%I:%M %p} – {res.end_time:%I:%M %p}'
    name = user.display_name
    code = verify_token(res)
    text = (f'Hi {name},\n\n'
            f'Your reservation has been approved.\n\n'
            f'Receipt no.: {receipt_number(res)}\n'
            f'Room: {room}\n'
            f'Date & time: {when}\n'
            f'Purpose: {res.purpose}\n'
            f'Participants: {res.participants}\n\n'
            f'Your receipt (with its verification QR code) is attached as a PDF.\n'
            f'Verify online: {verify_url}\n\n'
            f'No camera? Paste this code on the Scan QR page:\n{code}\n\n'
            f'Classroom and Learning Space Reservation System')
    html = f'''<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#1f2937">
  <div style="background:#123B70;color:#fff;padding:18px 22px;border-radius:12px 12px 0 0">
    <div style="font-size:18px;font-weight:bold">Reservation approved</div>
    <div style="font-size:13px;opacity:.8">Receipt {escape(receipt_number(res))}</div>
  </div>
  <div style="border:1px solid #dbe3f0;border-top:0;padding:22px;border-radius:0 0 12px 12px">
    <p>Hi {escape(name)},</p>
    <p>Your reservation request was <strong style="color:#12b76a">approved</strong>.</p>
    <table style="width:100%;font-size:14px;border-collapse:collapse">
      <tr><td style="padding:6px 0;color:#6b7280;width:130px">Room</td><td><strong>{escape(room)}</strong></td></tr>
      <tr><td style="padding:6px 0;color:#6b7280">Date &amp; time</td><td><strong>{escape(when)}</strong></td></tr>
      <tr><td style="padding:6px 0;color:#6b7280">Purpose</td><td>{escape(res.purpose)}</td></tr>
      <tr><td style="padding:6px 0;color:#6b7280">Participants</td><td>{res.participants}</td></tr>
    </table>
    <p style="margin-top:18px;font-size:14px">Your receipt is attached as a PDF. Show the QR code below when it is checked.</p>
    <div style="text-align:center;margin:20px 0 8px">
      <div style="font-weight:bold;color:#123B70;margin-bottom:8px">Verification QR</div>
      <img src="cid:receipt-qr" width="220" height="220" alt="Receipt QR code" style="border:1px solid #dbe3f0;border-radius:10px;padding:8px;background:#fff">
      <div style="font-size:12px;color:#6b7280;margin:14px 0 6px">No camera? Copy this code and paste it on the Scan QR page:</div>
      <div style="font-family:Consolas,Menlo,monospace;font-size:12px;background:#f3f6fc;border:1px dashed #b9c7e3;border-radius:8px;padding:10px;word-break:break-all;text-align:left">{escape(code)}</div>
    </div>
    <p style="text-align:center"><a href="{escape(verify_url)}" style="background:#123B70;color:#fff;padding:10px 18px;border-radius:999px;text-decoration:none;font-size:14px">Verify reservation</a></p>
    <p style="font-size:12px;color:#6b7280;margin-top:22px">Classroom and Learning Space Reservation System</p>
  </div>
</div>'''
    try:
        msg = ReceiptEmail(f'Reservation approved – {receipt_number(res)}', text,
                           settings.DEFAULT_FROM_EMAIL, [user.email],
                           qr_png=qr_png_bytes(verify_url),
                           pdf_bytes=build_receipt_pdf(res, verify_url),
                           pdf_name=receipt_filename(res))
        msg.attach_alternative(html, 'text/html')
        msg.send()
        return True
    except Exception:
        log.exception('Could not send approval email for reservation #%s', res.pk)
        return False