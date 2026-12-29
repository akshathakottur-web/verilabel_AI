"""The AI model (Groq) works TOGETHER with YOLO and OCR.

What it adds:
  1. Is this a packaged FOOD product at all?  (a photo of a shoe should not get a compliance score)
  2. The product's name, brand and TYPE (pickle, soup, ...). The type drives the Alternatives box.
  3. Help with fields OCR could not read, but ONLY when the AI quotes the words from the OCR
     text as evidence. A value without evidence is thrown away, so the AI can never invent a
     date or a quantity to make a rule pass.

It never decides alone: a "not food" answer is only accepted when YOLO and OCR agree (see
is_clearly_not_food). If Groq is off, slow or wrong, the scan simply goes on without it.
"""
import re

from rapidfuzz import fuzz

from compliance.categories import CATEGORIES, KEYS
from compliance.engine import score_fields

from . import groq_client

LABEL_CLASSES = {'nutrition_table', 'ingredients', 'fssai_no', 'allergen', 'veg_symbol', 'nonveg_symbol', 'fssai_logo'}
REPAIRABLE = {
    'ingredients': ('List of ingredients', 10),
    'allergens': ('Allergens', 3),
    'net_quantity': ('Net quantity', 1),
    'manufacturing_date': ('Manufacturing date', 4),
    'expiry_date': ('Expiry or best-before date', 4),
    'manufacturer_address': ('Manufacturer address', 10),
}
AI_FIELD_CONFIDENCE = 0.45      # shows as "Please check" on the result page
AI_NAME_CONFIDENCE = 0.75
NOT_FOOD_MIN_CONFIDENCE = 0.75
MIN_NAME_CONFIDENCE = 0.6
OCR_TEXT_LIMIT = 6000


def ocr_text_of(vision_results):
    parts = []
    for number, result in enumerate(vision_results, start=1):
        lines = sorted(result.get('ocr_lines', []), key=lambda l: (l['box'][1], l['box'][0]))
        if lines:
            parts.append('--- photo %d ---\n' % number + '\n'.join(str(l.get('text', '')) for l in lines))
    return '\n'.join(parts)[:OCR_TEXT_LIMIT]


def yolo_summary(vision_results):
    counts = {}
    for result in vision_results:
        for d in result.get('detections', []):
            if float(d.get('confidence', 0)) >= 0.4:
                counts[d['class']] = counts.get(d['class'], 0) + 1
    return counts


def build_messages(ocr_text, yolo, image_parts):
    types = ', '.join(KEYS)
    prompt = (
        'You help an Indian food-label checking app. You get photos of ONE product plus what the '
        'object detector (YOLO) and the text reader (OCR) found.\n'
        'Answer with ONE JSON object only, with exactly these keys:\n'
        '{"is_food": true or false, "food_confidence": number 0 to 1, "reason": one short sentence,\n'
        ' "product_name": the product name as printed (brand + variant) or "",\n'
        ' "brand": brand or "", "category": one of [' + types + ', other],\n'
        ' "fields": {optional, only for ingredients, allergens, net_quantity, manufacturing_date, '
        'expiry_date, manufacturer_address; each as {"value": "...", "evidence": "..."}}}\n'
        'Rules:\n'
        '- is_food is true only for a packaged food or drink that people eat or drink.\n'
        '- In "fields" include a field ONLY if you are sure it is printed, and "evidence" must be the '
        'exact words copied from the OCR TEXT below. Never guess or invent a value.\n'
        '- category must be the product type, for example a pickle is "pickle" and a soup is "soup".\n\n'
        'YOLO found (class: count): ' + (', '.join('%s: %d' % kv for kv in sorted(yolo.items())) or 'nothing') + '\n\n'
        'OCR TEXT:\n' + (ocr_text or '(no text was read)'))
    content = [{'type': 'text', 'text': prompt}] + list(image_parts)
    return [
        {'role': 'system', 'content': 'You are careful and precise. You reply with valid JSON only.'},
        {'role': 'user', 'content': content},
    ]


def _text(value, limit):
    return ' '.join(str(value or '').split())[:limit]


def _number(value, default=0.0):
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def normalise(raw):
    """Clean up the model's answer: right types, known category, known fields only."""
    if not isinstance(raw, dict):
        raise groq_client.GroqUnavailable('The AI answer had the wrong shape.')
    is_food = raw.get('is_food')
    if isinstance(is_food, str):
        is_food = {'true': True, 'false': False}.get(is_food.strip().lower())
    if not isinstance(is_food, bool):
        is_food = None
    category = _text(raw.get('category'), 30).lower()
    fields = {}
    if isinstance(raw.get('fields'), dict):
        for key, entry in raw['fields'].items():
            if key in REPAIRABLE and isinstance(entry, dict):
                value, evidence = _text(entry.get('value'), 400), _text(entry.get('evidence'), 400)
                if value and evidence:
                    fields[key] = {'value': value, 'evidence': evidence}
    return {
        'is_food': is_food,
        'food_confidence': _number(raw.get('food_confidence')),
        'reason': _text(raw.get('reason'), 300),
        'product_name': _text(raw.get('product_name'), 120),
        'brand': _text(raw.get('brand'), 80),
        'category': category if category in KEYS else 'other',
        'fields': fields,
    }


def squash(text):
    return re.sub(r'[^a-z0-9]+', ' ', str(text or '').lower()).strip()


def in_ocr_text(snippet, ocr_text):
    """True when the quoted words really appear in the OCR text (small spelling slips allowed)."""
    a, b = squash(snippet), squash(ocr_text)
    if len(a) < 4 or not b:
        return False
    return a in b or fuzz.partial_ratio(a, b) >= 90


def name_is_grounded(name, ocr_text):
    """At least one real word of the name (4+ letters) is in the OCR text."""
    words = [w for w in squash(name).split() if len(w) >= 4]
    text = squash(ocr_text)
    return any(w in text or fuzz.partial_ratio(w, text) >= 90 for w in words)


def is_clearly_not_food(analysis, vision_results, fields):
    """Reject a photo only when the AI is sure AND YOLO and OCR found almost nothing of a food label."""
    if analysis.get('is_food') is not False or analysis.get('food_confidence', 0) < NOT_FOOD_MIN_CONFIDENCE:
        return False
    classes = {d['class'] for v in vision_results for d in v.get('detections', [])
               if float(d.get('confidence', 0)) >= 0.4 and d['class'] in LABEL_CLASSES}
    found = sum(1 for k in ('ingredients', 'nutrition', 'fssai_licence_number', 'allergens')
                if (fields.get(k) or {}).get('found'))
    return len(classes) < 2 and found < 2


def apply_analysis(fields, analysis, vision_results):
    """Returns (new_fields, applied) where applied lists what the AI helped with."""
    ocr_text = ocr_text_of(vision_results)
    new_fields = {k: dict(v) for k, v in fields.items()}
    applied = []

    for key, entry in analysis.get('fields', {}).items():
        label, min_length = REPAIRABLE[key]
        current = new_fields.get(key) or {'found': False, 'confidence': 0.0}
        if current.get('found') and float(current.get('confidence') or 0) >= 0.5:
            continue                                   # OCR already read it well
        if len(entry['value']) < min_length or not in_ocr_text(entry['evidence'], ocr_text):
            continue                                   # no proof in the OCR text: ignore
        if key in ('net_quantity', 'manufacturing_date', 'expiry_date') and not re.search(r'\d', entry['value']):
            continue
        new_fields[key] = {'found': True, 'value': entry['value'], 'confidence': AI_FIELD_CONFIDENCE,
                           'photo': None, 'source': 'groq'}
        applied.append(label)

    name = analysis.get('product_name')
    if name and analysis.get('is_food') is not False and analysis.get('food_confidence', 0) >= MIN_NAME_CONFIDENCE \
            and name_is_grounded(name, ocr_text):
        current_name = (new_fields.get('food_name') or {}).get('value')
        if squash(current_name) != squash(name):
            new_fields['food_name'] = {'found': True, 'value': name, 'confidence': AI_NAME_CONFIDENCE,
                                       'photo': None, 'source': 'groq'}
            applied.append('Name of the food')
    return new_fields, applied


def assist(image_paths, vision_results, fields, compliance):
    """Run the AI model. Returns (fields, compliance, analysis). analysis is None when not used;
    {"available": False, ...} when Groq failed; otherwise the cleaned answer (with "not_food")."""
    if not groq_client.is_enabled():
        return fields, compliance, None
    try:
        parts = groq_client.image_parts(image_paths) if getattr(groq_client.settings, 'GROQ_SEND_IMAGES', True) else []
        messages = build_messages(ocr_text_of(vision_results), yolo_summary(vision_results), parts)
        analysis = normalise(groq_client.chat_json(messages))
    except groq_client.GroqUnavailable as error:
        return fields, compliance, {'available': False, 'reason': str(error)[:200]}
    except Exception as error:           # never let the AI step break a scan
        return fields, compliance, {'available': False, 'reason': 'Unexpected: %s' % str(error)[:150]}

    analysis.update({'available': True, 'model': groq_client.settings.GROQ_MODEL,
                     'used_images': bool(parts), 'applied': [], 'notes': [], 'not_food': False})
    if is_clearly_not_food(analysis, vision_results, fields):
        analysis['not_food'] = True
        return fields, compliance, analysis
    if analysis['is_food'] is False:
        analysis['notes'].append('The AI doubted that this is a food product, but the detector and the '
                                 'text reader found food-label items, so the check went on.')

    new_fields, applied = apply_analysis(fields, analysis, vision_results)
    analysis['applied'] = applied
    if applied:
        photo_count = compliance.get('photo_count')
        warning = compliance.get('image_quality_warning')
        compliance = score_fields(new_fields, vision_results)
        compliance['image_quality_warning'] = warning
        if photo_count:
            compliance['photo_count'] = photo_count
        fields = new_fields
    return fields, compliance, analysis
