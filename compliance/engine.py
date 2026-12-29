import re

from django.conf import settings

from .default_rules import DEFAULT_RULES
from .extraction import extract_fields
from .models import Rule
from .rule_logic import evaluate_rules


def get_active_rules():
    """Rules come from the database. If the table is empty, the default rules are used."""
    if not Rule.objects.exists():
        return [dict(rule) for rule in DEFAULT_RULES if rule['enabled']]
    return [
        {
            'rule_id': rule.rule_id,
            'name': rule.name,
            'check_type': rule.check_type,
            'field_key': rule.field_key,
            'weight': rule.weight,
            'enabled': rule.enabled,
        }
        for rule in Rule.objects.filter(enabled=True).order_by('id')
    ]


def detections_with_logo_text(vision_result):
    """The trained YOLO model has no fssai_logo class. If OCR read the logo's own word "fssai"
    on a line by itself, record it as a logo detection that came from text."""
    detections = list(vision_result.get('detections', []))
    if any(d.get('class') == 'fssai_logo' for d in detections):
        return detections
    for line in vision_result.get('ocr_lines', []):
        text = str(line.get('text', '')).strip()
        # The logo's own word is printed in lower case ("fssai"), often next to "Lic No: ...".
        # Ordinary printed text says "FSSAI Lic. No." in capitals, which does not count.
        looks_like_logo = (re.fullmatch(r'\W*fssai\W*', text, re.I)
                           or re.search(r'(?<![A-Za-z])fssai(?![A-Za-z])', text))
        if looks_like_logo and float(line.get('confidence', 0)) >= 0.5:
            detections.append({'class': 'fssai_logo', 'confidence': round(float(line['confidence']), 3),
                               'box': line['box'], 'source': 'ocr_text'})
            break
    return detections


def name_size(vision_result, name):
    """Prioritize an explicit product-title line when choosing between photos."""
    lines = [l for l in vision_result.get('ocr_lines', []) if l.get('box')]
    heights = sorted(l['box'][3] - l['box'][1] for l in lines)

    if not heights or not name:
        return 0.0

    median = heights[len(heights) // 2] or 1

    def normalize(value):
        return re.sub(r'[^a-z0-9]+', '', str(value).lower())

    target = normalize(name)

    for line in lines:
        raw = str(line.get('text', '')).strip()
        if 'prepared food' in raw.lower():
            title = re.sub(
                r'\s*\[.*?prepared\s+food.*$',
                '',
                raw,
                flags=re.I
            ).strip(" -:;,.")
            if normalize(title) == target:
                return 1000.0 + (
                    (line['box'][3] - line['box'][1]) / median
                )

    for line in lines:
        if normalize(line.get('text', '')) == target:
            return (line['box'][3] - line['box'][1]) / median

    return 0.0


def merge_fields(fields_per_photo, name_sizes):
    """One product, several photos. For every field take the best reading across the photos
    (a field found in no photo stays 'not found'). 'photo' says which photo it came from."""
    merged = {}
    for key in fields_per_photo[0]:
        found = [(i, f[key]) for i, f in enumerate(fields_per_photo) if f[key]['found']]
        if not found:
            merged[key] = fields_per_photo[0][key]
            continue
        if key == 'food_name':
            best = max(found, key=lambda t: (name_sizes[t[0]], t[1]['confidence']))
        elif key == 'nutrition':
            best = max(found, key=lambda t: (len(t[1]['value']), t[1]['confidence']))
        else:
            best = max(found, key=lambda t: t[1]['confidence'])
        merged[key] = dict(best[1], photo=best[0] + 1)
    return merged


def run_compliance_multi(vision_results):
    """Takes the VISION RESULTS of all photos of one product, returns the same pair as run_compliance."""
    if len(vision_results) == 1:
        return run_compliance(vision_results[0])
    fields_per_photo = [extract_fields(v) for v in vision_results]
    sizes = [name_size(v, f['food_name']['value']) for v, f in zip(vision_results, fields_per_photo)]
    extracted_fields = merge_fields(fields_per_photo, sizes)
    result = score_fields(extracted_fields, vision_results)
    result['photo_count'] = len(vision_results)
    return extracted_fields, result


def score_fields(extracted_fields, vision_results):
    """The rules on ready-made fields (also used again after the AI model has helped)."""
    detections = []
    for v in vision_results:
        detections.extend(detections_with_logo_text(v))
    results, score, verdict = evaluate_rules(
        get_active_rules(),
        extracted_fields,
        detections,
        partial_min=settings.VERDICT_PARTIAL_MIN,
    )
    return {
        'image_quality_warning': None,
        'rules': results,
        'score': score,
        'verdict': verdict,
    }


def run_compliance(vision_result):
    """Takes a VISION RESULT, returns (extracted_fields, compliance_result)."""
    extracted_fields = extract_fields(vision_result)
    results, score, verdict = evaluate_rules(
        get_active_rules(),
        extracted_fields,
        detections_with_logo_text(vision_result),
        partial_min=settings.VERDICT_PARTIAL_MIN,
    )
    compliance_result = {
        'image_quality_warning': None,
        'rules': results,
        'score': score,
        'verdict': verdict,
    }
    return extracted_fields, compliance_result
