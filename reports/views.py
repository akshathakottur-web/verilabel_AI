"""PDF reports and the Alternatives API.

GET /api/scans/<id>/report/        PDF of one product (owner, Admin, or an Inspector for customer scans)
GET /api/scans/<id>/alternatives/  healthier + inspector-verified products (JSON)
GET /api/inspector/report/?date=   the inspector's daily report as a PDF
GET /api/inspector/summary/?date=  the same day as counts (JSON)
"""
import io
from datetime import datetime, time, timedelta
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsInspectorOrAdmin
from compliance.health import grade_for_fields
from scans.models import Scan
from scans.permissions import can_view_scan

from .alternatives import build_alternatives

FIELD_LABELS = [
    ('food_name', 'Name of the food'),
    ('ingredients', 'Ingredients'),
    ('nutrition', 'Nutrition (per 100 g)'),
    ('allergens', 'Allergens'),
    ('net_quantity', 'Net quantity'),
    ('manufacturing_date', 'Manufacturing date'),
    ('expiry_date', 'Expiry / best before'),
    ('fssai_licence_number', 'FSSAI licence number'),
    ('manufacturer_address', 'Manufacturer address'),
    ('veg_nonveg_mark', 'Veg / non-veg mark'),
]
VERDICT_TEXT = {'COMPLIANT': 'Compliant', 'PARTIAL': 'Partially compliant',
                'NON_COMPLIANT': 'Non-compliant'}
GREEN, RED, DEEP = '#1b7a3d', '#b3261e', '#0f3d2e'


def text(value):
    """Safe for a PDF paragraph: escapes < > & and swaps characters the built-in
    PDF font cannot draw (for example Hindi) for '?'."""
    value = '' if value is None else str(value)
    value = value.encode('latin-1', 'replace').decode('latin-1')
    return escape(value)


def field_text(key, field):
    value = field.get('value')
    if key == 'nutrition' and isinstance(value, dict):
        return ', '.join(f'{k}: {v}' for k, v in value.items())
    if key == 'veg_nonveg_mark':
        return 'Non-vegetarian' if value == 'nonveg' else 'Vegetarian'
    return value


def how_sure(field):
    if not field.get('found'):
        return 'Not found'
    confidence = float(field.get('confidence') or 0)
    if confidence >= 0.7:
        return 'Clear'
    if confidence >= 0.5:
        return 'OK'
    return 'Please check'


def decision_markup(decision):
    """A green tick or a red dot (drawn with the built-in ZapfDingbats font) plus a word."""
    if decision == 'verified':
        return f'<font name="ZapfDingbats" color="{GREEN}">4</font> <b>Verified</b>'
    if decision == 'not_verified':
        return f'<font name="ZapfDingbats" color="{RED}">l</font> <b>Not verified</b>'
    return 'Not reviewed yet'


def photo_flowable(path, max_w, max_h):
    """A picture scaled to fit, or None if the file cannot be read."""
    try:
        with PILImage.open(path) as pic:
            w, h = pic.size
        scale = min(max_w / w, max_h / h)
        return RLImage(path, width=w * scale, height=h * scale)
    except Exception:
        return None


def scan_photo_paths(scan):
    paths = [p.image.path for p in scan.images.all()]
    return paths or ([scan.image.path] if scan.image else [])


def header_style(table_style, columns):
    table_style += [('BACKGROUND', (0, 0), (columns - 1, 0), colors.HexColor(DEEP)),
                    ('TEXTCOLOR', (0, 0), (columns - 1, 0), colors.white),
                    ('FONTSIZE', (0, 0), (-1, -1), 9),
                    ('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP')]
    return table_style


# ----------------------------------------------------------------- one product
def build_pdf(scan):
    styles = getSampleStyleSheet()
    small = ParagraphStyle('small', parent=styles['BodyText'], fontSize=8, leading=10)
    body = ParagraphStyle('body9', parent=styles['BodyText'], fontSize=9, leading=11)

    result = scan.compliance_result or {}
    fields = scan.extracted_fields or {}
    rules = result.get('rules') or []
    verdict = VERDICT_TEXT.get(scan.verdict or result.get('verdict'), 'Not available')
    health = grade_for_fields(fields)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=f'Verilabel AI report {scan.id}')
    story = [
        Paragraph('Verilabel AI - FSSAI Label Compliance Report', styles['Title']),
        Paragraph(f'<b>Product:</b> {text(scan.product_name) or "Not read"}', styles['BodyText']),
        Paragraph(f'<b>Scan number:</b> {scan.id} &nbsp;&nbsp; <b>Scanned by:</b> '
                  f'{text(scan.uploaded_by.username)} &nbsp;&nbsp; <b>Date:</b> '
                  f'{timezone.localtime(scan.created_at):%d %b %Y, %H:%M}', styles['BodyText']),
        Paragraph(f'<b>Compliance score:</b> {scan.score if scan.score is not None else "n/a"}'
                  f' / 100 &nbsp;&nbsp; <b>Verdict:</b> {verdict}', styles['Heading3']),
    ]
    if health:
        story.append(Paragraph(f'<b>Nutrition grade:</b> {health["grade"]} '
                               '(approximate, from the values read on the label)', styles['BodyText']))

    photos = [photo_flowable(p, 42 * mm, 42 * mm) for p in scan_photo_paths(scan)]
    photos = [p for p in photos if p is not None]
    if photos:
        story += [Spacer(1, 3 * mm), Paragraph('Photos', styles['Heading2']), Table([photos])]

    story += [Spacer(1, 4 * mm), Paragraph('Inspector review', styles['Heading2'])]
    if scan.review_status == 'reviewed':
        reviewer = scan.reviewed_by.name if scan.reviewed_by else ''
        story.append(Paragraph(
            f'{decision_markup(scan.review_decision)} &nbsp; by {text(reviewer)} on '
            f'{timezone.localtime(scan.reviewed_at):%d %b %Y}', body))
        if scan.review_note:
            story.append(Paragraph('<b>Inspector comment:</b> ' + text(scan.review_note), body))
    else:
        story.append(Paragraph('Not reviewed yet.', body))
    if scan.customer_comment:
        story.append(Paragraph('<b>Customer comment:</b> ' + text(scan.customer_comment), body))

    story += [Spacer(1, 4 * mm), Paragraph('Mandatory items', styles['Heading2'])]
    rows = [['Rule', 'Item', 'Result', 'Reason']]
    for r in rules:
        rows.append([text(r.get('rule_id')), Paragraph(text(r.get('name')), body),
                     text(r.get('status')), Paragraph(text(r.get('reason')), body)])
    table = Table(rows, colWidths=[14 * mm, 55 * mm, 18 * mm, 93 * mm], repeatRows=1)
    style = header_style([], 4)
    for i, r in enumerate(rules, start=1):
        colour = colors.HexColor(GREEN) if r.get('status') == 'PASS' else colors.HexColor(RED)
        style += [('TEXTCOLOR', (2, i), (2, i), colour), ('FONTNAME', (2, i), (2, i), 'Helvetica-Bold')]
    table.setStyle(TableStyle(style))
    story.append(table)

    story += [Spacer(1, 6 * mm), Paragraph('What the AI read from the label', styles['Heading2'])]
    frows = [['Item', 'What was read', 'How sure']]
    for key, label in FIELD_LABELS:
        f = fields.get(key) or {'found': False}
        frows.append([Paragraph(text(label), body),
                      Paragraph(text(field_text(key, f)) if f.get('found') else '-', small),
                      how_sure(f)])
    ftable = Table(frows, colWidths=[40 * mm, 110 * mm, 30 * mm], repeatRows=1)
    ftable.setStyle(TableStyle(header_style([], 3)))
    story.append(ftable)

    story += [Spacer(1, 8 * mm),
              Paragraph('This report was produced automatically from photos of the label. Items marked '
                        '"Please check" were hard to read and should be verified on the physical pack.', small)]
    doc.build(story)
    return buffer.getvalue()


class ReportView(APIView):
    def get(self, request, scan_id):
        scan = (Scan.objects.select_related('uploaded_by', 'reviewed_by')
                .prefetch_related('images').filter(id=scan_id).first())
        if scan is None or not can_view_scan(request.user, scan):
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        if scan.status != 'done':
            return Response({'error': 'The report is not ready yet.'}, status=status.HTTP_400_BAD_REQUEST)
        response = HttpResponse(build_pdf(scan), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="verilabel-report-{scan.id}.pdf"'
        return response


# ----------------------------------------------------------------- alternatives
class AlternativesView(APIView):
    def get(self, request, scan_id):
        scan = (Scan.objects.select_related('uploaded_by', 'reviewed_by')
                .prefetch_related('images').filter(id=scan_id).first())
        if scan is None or not can_view_scan(request.user, scan):
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        if scan.status != 'done':
            return Response({'error': 'The result is not ready yet.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response(build_alternatives(scan))


# ----------------------------------------------------------------- inspector daily report
def day_from_request(request):
    """The ?date=YYYY-MM-DD of the request (today by default), or None if it is not a date."""
    raw = request.query_params.get('date')
    if not raw:
        return timezone.localdate()
    try:
        return datetime.strptime(raw, '%Y-%m-%d').date()
    except ValueError:
        return None


def reviewed_that_day(user, day):
    start = timezone.make_aware(datetime.combine(day, time.min))
    scans = (Scan.objects.filter(review_status='reviewed', reviewed_at__gte=start,
                                 reviewed_at__lt=start + timedelta(days=1))
             .select_related('uploaded_by', 'reviewed_by').prefetch_related('images')
             .order_by('reviewed_at'))
    if user.role != 'admin':
        scans = scans.filter(reviewed_by=user)
    return list(scans)


def day_counts(scans):
    verified = sum(1 for s in scans if s.review_decision == 'verified')
    return {
        'reviewed': len(scans),
        'verified': verified,
        'not_verified': sum(1 for s in scans if s.review_decision == 'not_verified'),
        'customer_products': sum(1 for s in scans if s.uploaded_by.role == 'customer'),
        'own_checks': sum(1 for s in scans if s.uploaded_by.role != 'customer'),
    }


class InspectorSummaryView(APIView):
    permission_classes = [IsAuthenticated, IsInspectorOrAdmin]

    def get(self, request):
        day = day_from_request(request)
        if day is None:
            return Response({'error': 'The date must look like 2026-12-31.'}, status=status.HTTP_400_BAD_REQUEST)
        data = day_counts(reviewed_that_day(request.user, day))
        data['date'] = day.isoformat()
        data['waiting_for_review'] = Scan.objects.filter(
            uploaded_by__role='customer', status='done', review_status='pending').count()
        return Response(data)


def build_daily_pdf(user, day, scans):
    styles = getSampleStyleSheet()
    body = ParagraphStyle('body9', parent=styles['BodyText'], fontSize=9, leading=11)
    counts = day_counts(scans)
    who = 'All inspectors' if user.role == 'admin' else f'{text(user.name)} ({text(user.username)})'

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f'Verilabel AI daily report {day.isoformat()}')
    story = [
        Paragraph('Verilabel AI - Daily Inspection Report', styles['Title']),
        Paragraph(f'<b>Inspector:</b> {who} &nbsp;&nbsp; <b>Date:</b> {day:%d %B %Y}', styles['BodyText']),
        Paragraph(f'<b>Generated:</b> {timezone.localtime():%d %b %Y, %H:%M}', styles['BodyText']),
        Spacer(1, 4 * mm),
    ]
    summary = Table([
        ['Products reviewed', 'Verified (green tick)', 'Not verified (red dot)'],
        [str(counts['reviewed']),
         Paragraph(f'<font name="ZapfDingbats" color="{GREEN}">4</font> <b>{counts["verified"]}</b>', body),
         Paragraph(f'<font name="ZapfDingbats" color="{RED}">l</font> <b>{counts["not_verified"]}</b>', body)],
    ], colWidths=[60 * mm, 60 * mm, 60 * mm])
    summary.setStyle(TableStyle(header_style([('FONTSIZE', (0, 1), (-1, 1), 16)], 3)))
    story += [summary, Spacer(1, 2 * mm),
              Paragraph(f'Customer products: {counts["customer_products"]} &nbsp;&nbsp; '
                        f'Own checks: {counts["own_checks"]}', body),
              Spacer(1, 5 * mm), Paragraph('Products reviewed', styles['Heading2'])]

    if not scans:
        story.append(Paragraph('No product was reviewed on this day.', body))
    else:
        rows = [['#', 'Time', 'Photo', 'Product', 'Score', 'Decision', 'Comment']]
        for number, scan in enumerate(scans, start=1):
            paths = scan_photo_paths(scan)
            thumb = photo_flowable(paths[0], 16 * mm, 16 * mm) if paths else None
            source = ('Customer: ' + text(scan.uploaded_by.name)) if scan.uploaded_by.role == 'customer' else 'Own check'
            rows.append([
                str(number), f'{timezone.localtime(scan.reviewed_at):%H:%M}', thumb or '',
                Paragraph(f'<b>{text(scan.product_name) or "Unnamed"}</b><br/>{source}', body),
                '' if scan.score is None else f'{scan.score}',
                Paragraph(decision_markup(scan.review_decision), body),
                Paragraph(text(scan.review_note) or '-', body),
            ])
        table = Table(rows, colWidths=[8 * mm, 13 * mm, 19 * mm, 48 * mm, 12 * mm, 30 * mm, 56 * mm], repeatRows=1)
        table.setStyle(TableStyle(header_style([], 7)))
        story.append(table)
    story += [Spacer(1, 8 * mm),
              Paragraph('Prepared from the Verilabel AI review records for submission to the supervisor.',
                        ParagraphStyle('s', parent=body, fontSize=8))]
    doc.build(story)
    return buffer.getvalue()


class InspectorReportView(APIView):
    permission_classes = [IsAuthenticated, IsInspectorOrAdmin]

    def get(self, request):
        day = day_from_request(request)
        if day is None:
            return Response({'error': 'The date must look like 2026-12-31.'}, status=status.HTTP_400_BAD_REQUEST)
        scans = reviewed_that_day(request.user, day)
        response = HttpResponse(build_daily_pdf(request.user, day, scans), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="verilabel-daily-report-{day.isoformat()}.pdf"'
        return response
