import logging

from celery import shared_task

from compliance.barcode import find_barcode
from compliance.engine import run_compliance_multi
from scans.models import Scan

from . import ai_assist
from .vision_adapter import get_vision_result

logger = logging.getLogger(__name__)


@shared_task
def process_scan(scan_id):
    scan = Scan.objects.filter(id=scan_id).first()
    if scan is None:
        return

    scan.status = 'processing'
    scan.save(update_fields=['status'])

    try:
        # One product can have several photos (front, back, side...). Old scans have none in
        # ScanImage, so fall back to the single Scan.image.
        paths = [photo.image.path for photo in scan.images.all()] or [scan.image.path]
        results = [get_vision_result(path) for path in paths]
        # One photo keeps the old shape; several are stored together under "images".
        scan.vision_result = results[0] if len(results) == 1 else {'images': results}

        usable_index = [i for i, r in enumerate(results)
                        if (r.get('image_quality') or {}).get('status') != 'too_low']
        usable = [results[i] for i in usable_index]
        usable_paths = [paths[i] for i in usable_index]
        if not usable:
            reason = (results[0].get('image_quality') or {}).get('reason')
            scan.status = 'low_quality'
            scan.compliance_result = {
                'image_quality_warning': reason or 'The photo quality is too low.',
                'rules': [],
                'score': None,
                'verdict': None,
            }
            scan.score = None
            scan.verdict = ''
        else:
            extracted_fields, compliance_result = run_compliance_multi(usable)
            # The AI model (Groq) looks at the photos together with what YOLO and OCR found.
            extracted_fields, compliance_result, analysis = ai_assist.assist(
                usable_paths, usable, extracted_fields, compliance_result)
            scan.ai_analysis = analysis

            if analysis and analysis.get('not_food'):
                scan.status = 'not_food'
                scan.product_name = (analysis.get('product_name') or '')[:200]
                scan.compliance_result = {'image_quality_warning': None, 'rules': [], 'score': None,
                                          'verdict': None}
                scan.score = None
                scan.verdict = ''
                scan.save()
                return

            skipped = len(results) - len(usable)
            if skipped:
                compliance_result['image_quality_warning'] = (
                    f'{skipped} of {len(results)} photos were too unclear and were not used.')
            scan.extracted_fields = extracted_fields
            scan.barcode = find_barcode(usable)
            scan.compliance_result = compliance_result
            scan.score = compliance_result.get('score')
            scan.verdict = compliance_result.get('verdict') or ''
            food_name = (extracted_fields.get('food_name') or {}).get('value') or ''
            if analysis and analysis.get('available') and analysis.get('product_name') \
                    and analysis.get('food_confidence', 0) >= ai_assist.MIN_NAME_CONFIDENCE:
                food_name = analysis['product_name']
            scan.product_name = str(food_name)[:200]
            if analysis and analysis.get('available') and analysis.get('category') not in (None, '', 'other'):
                scan.category = analysis['category']
            scan.status = 'done'
    except Exception as error:
        logger.exception('Scan %s failed', scan_id)   # full red error in the server terminal
        scan.status = 'failed'
        scan.error_message = (type(error).__name__ + ': ' + str(error))[:1000]

    scan.save()
