"""PDF compliance report: GET /api/scans/<scan_id>/report/

Rules from contracts/API_CONTRACT.md:
  - needs the Token header like every other call
  - owner / Admin / Inspector-of-a-customer-scan may download (same rule as the scan page)
  - anyone else: 404 {"error": "Scan not found."}
  - scan not done yet: 400 {"error": "The report is not ready yet."}
"""
import io
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from scans.models import Scan
from scans.permissions import can_view_scan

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


def build_pdf(scan):
    styles = getSampleStyleSheet()
    small = ParagraphStyle('small', parent=styles['BodyText'], fontSize=8, leading=10)
    body = ParagraphStyle('body9', parent=styles['BodyText'], fontSize=9, leading=11)

    result = scan.compliance_result or {}
    fields = scan.extracted_fields or {}
    rules = result.get('rules') or []
    verdict = VERDICT_TEXT.get(scan.verdict or result.get('verdict'), 'Not available')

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
        Spacer(1, 4 * mm),
        Paragraph('Mandatory items', styles['Heading2']),
    ]

    rows = [['Rule', 'Item', 'Result', 'Reason']]
    for r in rules:
        rows.append([text(r.get('rule_id')), Paragraph(text(r.get('name')), body),
                     text(r.get('status')), Paragraph(text(r.get('reason')), body)])
    table = Table(rows, colWidths=[14 * mm, 55 * mm, 18 * mm, 93 * mm], repeatRows=1)
    style = [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f3d2e')),
             ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
             ('FONTSIZE', (0, 0), (-1, -1), 9),
             ('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
             ('VALIGN', (0, 0), (-1, -1), 'TOP')]
    for i, r in enumerate(rules, start=1):
        colour = colors.HexColor('#1b7a3d') if r.get('status') == 'PASS' else colors.HexColor('#b3261e')
        style.append(('TEXTCOLOR', (2, i), (2, i), colour))
        style.append(('FONTNAME', (2, i), (2, i), 'Helvetica-Bold'))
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
    ftable.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f3d2e')),
                                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                                ('FONTSIZE', (0, 0), (-1, -1), 9),
                                ('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
                                ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(ftable)

    if scan.review_status == 'reviewed':
        story += [Spacer(1, 6 * mm), Paragraph('Inspector review', styles['Heading2']),
                  Paragraph(f'Reviewed by {text(scan.reviewed_by.username if scan.reviewed_by else "")}'
                            f' on {timezone.localtime(scan.reviewed_at):%d %b %Y}. '
                            f'Confirmation: {text(scan.review_note)}', body)]
    story += [Spacer(1, 8 * mm),
              Paragraph('This report was produced automatically from a photo of the label. Items marked '
                        '"Please check" were hard to read and should be verified on the physical pack.', small)]
    doc.build(story)
    return buffer.getvalue()


class ReportView(APIView):
    def get(self, request, scan_id):
        scan = (Scan.objects.select_related('uploaded_by', 'reviewed_by')
                .filter(id=scan_id).first())
        if scan is None or not can_view_scan(request.user, scan):
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        if scan.status != 'done':
            return Response({'error': 'The report is not ready yet.'}, status=status.HTTP_400_BAD_REQUEST)
        response = HttpResponse(build_pdf(scan), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="verilabel-report-{scan.id}.pdf"'
        return response
