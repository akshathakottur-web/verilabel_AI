"""Shows what the AI read from a scan and why each rule passed or failed.

    python manage.py inspect_scan            (latest scan)
    python manage.py inspect_scan 5          (scan number 5)
    python manage.py inspect_scan --rerun    (run the compliance step again on the
                                              saved AI output and save the new result;
                                              fast, the photo is NOT read again)

The report is also saved to scan_report.txt in the project folder.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from compliance.engine import run_compliance_multi
from scans.models import Scan


def safe(text):
    """Windows terminals can fail on Hindi or special letters, so show them as '?'."""
    return str(text).encode('ascii', 'replace').decode('ascii')


def build_report(scan_id, status, error, vision, fields, compliance):
    out = []
    out.append('SCAN %s   status=%s' % (scan_id, status))
    if error:
        out.append('ERROR MESSAGE: ' + safe(error))
    quality = (vision or {}).get('image_quality', {})
    out.append('')
    out.append('1) IMAGE QUALITY: %s %s' % (quality.get('status'), safe(quality.get('reason', ''))))

    out.append('')
    out.append('2) YOLO DETECTIONS (class, confidence, box)')
    detections = (vision or {}).get('detections', [])
    if not detections:
        out.append('   (nothing detected)')
    for d in detections:
        out.append('   %-16s %.2f  %s' % (d.get('class'), float(d.get('confidence', 0)), d.get('box')))

    out.append('')
    out.append('3) OCR LINES (confidence, text)')
    lines = (vision or {}).get('ocr_lines', [])
    if not lines:
        out.append('   (no text read)')
    for l in lines:
        out.append('   %.2f  %s' % (float(l.get('confidence', 0)), safe(l.get('text', ''))))

    out.append('')
    out.append('4) FIELDS THE APP EXTRACTED FROM THE TEXT')
    for name, f in (fields or {}).items():
        out.append('   %-22s found=%-5s value=%s' % (name, f.get('found'), safe(f.get('value'))))

    out.append('')
    out.append('5) RULES')
    for r in (compliance or {}).get('rules', []):
        out.append('   %s %-4s %-34s %s' % (r.get('rule_id'), r.get('status'), safe(r.get('name')), safe(r.get('reason'))))
    out.append('   score=%s verdict=%s' % ((compliance or {}).get('score'), (compliance or {}).get('verdict')))
    return '\n'.join(out)


class Command(BaseCommand):
    help = 'Shows what the AI read for a scan and why each rule passed or failed.'

    def add_arguments(self, parser):
        parser.add_argument('scan_id', nargs='?', type=int)
        parser.add_argument('--rerun', action='store_true',
                            help='Run the compliance step again on the saved AI output and save it.')

    def handle(self, *args, **options):
        scans = Scan.objects.all()
        if options['scan_id']:
            scan = scans.filter(id=options['scan_id']).first()
        else:
            scan = scans.order_by('-id').first()
        if scan is None:
            self.stdout.write('No scan found.')
            return

        fields, compliance = scan.extracted_fields, scan.compliance_result
        if options['rerun'] and scan.vision_result:
            photos = (scan.vision_result or {}).get('images') or [scan.vision_result]
            fields, compliance = run_compliance_multi(photos)
            scan.extracted_fields = fields
            scan.compliance_result = compliance
            scan.score = compliance.get('score')
            scan.verdict = compliance.get('verdict') or ''
            scan.save()
            self.stdout.write('Compliance step run again and saved.\n')

        vision = scan.vision_result or {}
        photos = vision.get('images') or [vision]
        report = build_report(scan.id, scan.status, scan.error_message,
                              photos[0], fields, compliance)
        for number, extra in enumerate(photos[1:], start=2):
            report += '\n\n----- PHOTO %d -----\n' % number
            report += build_report(scan.id, scan.status, '', extra, {}, {})
        path = Path(settings.BASE_DIR) / 'scan_report.txt'
        path.write_text(report, encoding='utf-8')
        self.stdout.write(report)
        self.stdout.write('\nSaved to ' + str(path))
