"""Reservation receipts. Built on demand from the Reservation row, so nothing extra is stored."""
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

import segno
from django.core import signing
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor('#123B70')
MUTED = colors.HexColor('#6b7a90')
LINE = colors.HexColor('#dbe3f0')
SOFT = colors.HexColor('#F3F6FC')

STATUS_NOTE = {
    'approved': 'Your reservation is approved. The room is reserved for the date and time shown.',
    'completed': 'This reservation has been completed.',
}


def receipt_number(res):
    """Stable, human-readable number, e.g. RCP-2026-000012."""
    return f'RCP-{timezone.localtime(res.created_at):%Y}-{res.pk:06d}'


def receipt_filename(res):
    return f'{receipt_number(res)}.pdf'


# ---------- QR verification ----------
# The QR code holds a link containing a *signed* token (reservation id + signature made with SECRET_KEY).
# A receipt cannot be forged or edited to point at another reservation, and the page the link opens
# always reads the live reservation, so a cancelled booking stops verifying immediately.
TOKEN_SALT = 'reservation-receipt'


def verify_token(res):
    return signing.dumps(res.pk, salt=TOKEN_SALT)


def read_token(token):
    """Return the reservation id inside a token, or None if it was altered or is not ours."""
    try:
        return int(signing.loads(token, salt=TOKEN_SALT))
    except (signing.BadSignature, ValueError, TypeError):
        return None


def qr_svg_uri(url):
    return segno.make(url, error='m').svg_data_uri(scale=5, border=2)


def qr_png_bytes(url):
    buf = BytesIO()
    segno.make(url, error='m').save(buf, kind='png', scale=8, border=2)
    return buf.getvalue()


def check_receipt(res):
    """Decide whether a receipt is genuine right now. Returns (ok, headline, detail, timing)."""
    if res.status in ('approved', 'completed'):
        now = timezone.localtime()
        end_dt = timezone.make_aware(datetime.combine(res.reservation_date, res.end_time))
        timing = 'Upcoming' if now < res.start_dt else ('Happening now' if now <= end_dt else 'Finished')
        return True, 'Valid receipt', 'This reservation is approved and recorded in the system.', timing
    why = {
        'pending': 'This reservation is still waiting for approval, so it has no valid receipt yet.',
        'rejected': 'This reservation was rejected.',
        'cancelled': 'This reservation was cancelled.',
    }.get(res.status, 'This reservation is not active.')
    return False, 'Not valid', why, ''


def _p(text, style):
    return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)


def build_receipt_pdf(res, verify_url=None):
    """Return the receipt for `res` as PDF bytes. With `verify_url`, a QR code for it is printed on the page."""
    base = getSampleStyleSheet()['Normal']
    body = ParagraphStyle('body', parent=base, fontName='Helvetica', fontSize=10, leading=14)
    label = ParagraphStyle('label', parent=body, textColor=MUTED, fontSize=9)
    value = ParagraphStyle('value', parent=body, fontName='Helvetica-Bold')
    small = ParagraphStyle('small', parent=body, fontSize=8.5, leading=12, textColor=MUTED)
    title = ParagraphStyle('title', parent=body, fontName='Helvetica-Bold', fontSize=20, leading=24, textColor=NAVY)
    brand = ParagraphStyle('brand', parent=body, fontName='Helvetica-Bold', fontSize=10, textColor=NAVY)
    right = ParagraphStyle('right', parent=body, alignment=TA_RIGHT)
    right_bold = ParagraphStyle('rightb', parent=value, alignment=TA_RIGHT)

    user, room = res.user, res.classroom
    when = timezone.localtime
    issued = when(res.reviewed_at or res.created_at)          # issued when the administrator approved it

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f'Reservation receipt {receipt_number(res)}',
                            author='Classroom and Learning Space Reservation System')
    width = A4[0] - 40 * mm - 12          # minus the frame's default 6pt padding on each side
    story = []

    # header: system name left, receipt number right
    head = Table([[
        [_p('Classroom and Learning Space', brand), _p('Reservation System', brand), Spacer(1, 6),
         _p('Reservation receipt', title)],
        [_p('Receipt no.', right), _p(receipt_number(res), right_bold), Spacer(1, 4),
         _p('Issued', right), _p(f'{issued:%b %d, %Y, %I:%M %p}', right_bold)],
    ]], colWidths=[width * 0.58, width * 0.42])
    head.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                              ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 8), HRFlowable(width='100%', thickness=1.2, color=NAVY), Spacer(1, 10)]

    # status banner
    banner = Table([[_p(f'Status: {res.get_status_display()}', value)],
                    [_p(STATUS_NOTE.get(res.status, ''), body)]], colWidths=[width])
    banner.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), SOFT), ('BOX', (0, 0), (-1, -1), 0.6, LINE),
                                ('LEFTPADDING', (0, 0), (-1, -1), 10), ('RIGHTPADDING', (0, 0), (-1, -1), 10),
                                ('TOPPADDING', (0, 0), (0, 0), 8), ('BOTTOMPADDING', (0, 1), (0, 1), 8),
                                ('TOPPADDING', (0, 1), (0, 1), 0), ('BOTTOMPADDING', (0, 0), (0, 0), 2)]))
    story += [banner, Spacer(1, 10)]

    def section(heading, rows):
        data = [[_p(k, label), _p(v, value)] for k, v in rows if v not in (None, '')]
        t = Table(data, colWidths=[width * 0.30, width * 0.70])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LINEBELOW', (0, 0), (-1, -2), 0.4, LINE),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 4),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]))
        return [_p(heading, ParagraphStyle('h', parent=body, fontName='Helvetica-Bold', fontSize=11, textColor=NAVY,
                                           spaceAfter=3)), t, Spacer(1, 10)]

    story += section('Reserved by', [
        ('Name', user.display_name),
        ('Role', user.get_role_display()),
        ('Student / Employee ID', user.student_or_employee_id),
        ('Department / Course', user.department),
        ('Email', user.email),
    ])
    story += section('Reservation details', [
        ('Reservation ID', f'#{res.pk}'),
        ('Room', f'Room {room.room_number}'),
        ('Building', room.building.name),
        ('Room type', room.get_room_type_display()),
        ('Date', f'{res.reservation_date:%A, %B %d, %Y}'),
        ('Time', f'{res.start_time:%I:%M %p} - {res.end_time:%I:%M %p}'),
        ('Purpose', res.purpose),
        ('Participants', res.participants),
        ('Notes', res.additional_notes),
        ('Submitted', f'{when(res.created_at):%b %d, %Y, %I:%M %p}'),
    ])
    if res.reviewed_by:
        story += section('Approval', [
            ('Approved by', res.reviewed_by.display_name),
            ('Approved on', f'{issued:%b %d, %Y, %I:%M %p}'),
        ])

    if verify_url:
        url_style = ParagraphStyle('url', parent=small, fontSize=6.5, leading=8, wordWrap='CJK')
        qr_block = Table([[
            Image(BytesIO(qr_png_bytes(verify_url)), width=30 * mm, height=30 * mm),
            [_p('Scan to verify this receipt', value), Spacer(1, 2),
             _p('Open Scan QR in the reservation system, or scan with a phone camera, to confirm that this '
                'receipt is genuine and the reservation is still approved.', small), Spacer(1, 3),
             _p(verify_url, url_style)],
        ]], colWidths=[34 * mm, width - 34 * mm])
        qr_block.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                      ('BOX', (0, 0), (-1, -1), 0.6, LINE), ('BACKGROUND', (0, 0), (-1, -1), SOFT),
                                      ('LEFTPADDING', (0, 0), (0, 0), 6), ('TOPPADDING', (0, 0), (-1, -1), 6),
                                      ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        story += [qr_block, Spacer(1, 12)]

    story += [HRFlowable(width='100%', thickness=0.5, color=LINE), Spacer(1, 6),
              _p('Keep this receipt as proof of your reservation.' if res.status == 'completed' else
                 'Keep this receipt as proof of your reservation. If your plans change, cancel it in the system '
                 'so the room can be used by others.', small)]
    doc.build(story)
    return buf.getvalue()