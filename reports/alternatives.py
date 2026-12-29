"""The Alternatives box: guess what the product is, then suggest healthier versions.

Three sources, all showing the SAME type of product (a pickle gets pickles, a soup gets soups):
  1. Open Food Facts (online): popular products of the same category with a better nutrition grade.
  2. Our own database: products that an inspector has marked Verified (green tick).
  3. The AI model (Groq): shop-style suggestions with search links (see ai_suggestions.py).
"""
from django.conf import settings

from compliance.categories import CATEGORIES, category_by_key, guess_category  # noqa: F401
from compliance.health import GRADE_ORDER, grade_for_fields, is_better
from scans.models import Scan

from . import ai_suggestions, off_client

MAX_CARDS = 6
normalise = off_client.normalise


def category_for(scan):
    """The product type: what the AI model decided, else a guess from the name."""
    return category_by_key(scan.category) or guess_category(scan.product_name)


def first_photo(scan):
    photos = list(scan.images.all())
    if photos:
        return photos[0].image.url
    return scan.image.url if scan.image else ''


def verified_products(scan, current, category):
    """Products an inspector marked Verified, most useful first."""
    wanted = category[0] if category else None
    cards = []
    candidates = (Scan.objects.filter(review_decision='verified', status='done')
                  .exclude(id=scan.id).select_related('reviewed_by').prefetch_related('images'))
    for other in candidates[:100]:
        if scan.barcode and other.barcode == scan.barcode:
            continue
        other_category = category_for(other)
        same = bool(wanted and other_category and other_category[0] == wanted)
        grade = grade_for_fields(other.extracted_fields)
        letter = grade['grade'] if grade else None
        if wanted and not same:
            continue                     # when we know the type, only suggest the same type
        if letter and current and is_better(letter, current['grade']):
            why = f"Nutrition grade {letter} (yours: {current['grade']}), verified by an inspector"
        elif same:
            why = 'Same type of product, verified by an inspector'
        else:
            why = 'Verified by an inspector'
        cards.append({
            'scan_id': other.id,
            'name': other.product_name or 'Unnamed product',
            'image_url': first_photo(other),
            'score': other.score,
            'verdict': other.verdict,
            'grade': letter,
            'verified_by': other.reviewed_by.name if other.reviewed_by else '',
            'verified_at': other.reviewed_at,
            'same_type': same,
            'why': why,
        })
    cards.sort(key=lambda c: (not c['same_type'],
                              GRADE_ORDER.index(c['grade']) if c['grade'] else 9,
                              -(c['score'] or 0)))
    return cards[:MAX_CARDS]


def build_alternatives(scan):
    fields = scan.extracted_fields or {}
    current = grade_for_fields(fields)
    name = (scan.product_name or '').strip()
    category = category_for(scan)
    notes = []
    online_error = ''
    identified = {'name': name, 'brand': (scan.ai_analysis or {}).get('brand', ''), 'image_url': '',
                  'barcode': scan.barcode or '', 'source': 'label'} if name else None
    healthier = []

    if getattr(settings, 'ALTERNATIVES_ONLINE', True):
        try:
            tags = []
            if scan.barcode:
                product = normalise(off_client.lookup_barcode(scan.barcode))
                if product:
                    identified = {'name': product['name'], 'brand': product['brand'],
                                  'image_url': product['image_url'], 'barcode': scan.barcode,
                                  'source': 'barcode'}
                    tags = [t for t in reversed(product['categories']) if t.startswith('en:')][:2]
                    if current is None and product['grade']:
                        current = {'grade': product['grade'], 'points': None, 'complete': False}
                else:
                    notes.append('The barcode was read but Open Food Facts does not know this product.')
            if category and category[2] not in tags:
                tags.append(category[2])
            if not tags:
                notes.append('We could not tell what type of product this is. '
                             'Correct the product name above to get online suggestions.')
            seen = set()
            for tag in tags[:2]:
                for grade in ('a', 'b'):
                    for raw in off_client.search_category(tag, grade):
                        item = normalise(raw)
                        if not item or not item['grade'] or not item['image_url']:
                            continue
                        if item['code'] == scan.barcode or item['name'].lower() in seen:
                            continue
                        if current:
                            if not is_better(item['grade'], current['grade']):
                                continue
                        elif item['grade'] not in ('A', 'B'):
                            continue
                        seen.add(item['name'].lower())
                        item['why'] = (f"Nutrition grade {item['grade']} (yours: {current['grade']})"
                                       if current else f"Nutrition grade {item['grade']}")
                        item['source'] = 'openfoodfacts'
                        healthier.append(item)
            healthier.sort(key=lambda c: (GRADE_ORDER.index(c['grade']), c['name'].lower()))
            healthier = healthier[:MAX_CARDS]
        except off_client.OffUnavailable as error:
            online_error = str(error)[:200]
            notes.append('Online suggestions could not be loaded.')
    else:
        notes.append('Online suggestions are switched off.')

    if current is None:
        notes.append('Not enough nutrition values were read to compare this product.')

    ai = ai_suggestions.suggest(scan, category, current)

    # Open Food Facts is often busy (HTTP 503). If the AI gave suggestions, do not show that
    # error on the page. The reason is still logged in the terminal by off_client.
    if online_error and ai and ai.get('items'):
        online_error = ''
        notes.remove('Online suggestions could not be loaded.')

    return {
        'identified': identified,
        'category': {'key': category[0], 'label': category[1]} if category else None,
        'your_grade': current,
        'healthier': healthier,
        'verified': verified_products(scan, current, category),
        'ai_suggestions': ai['items'] if ai else [],
        'ai_note': ai['note'] if ai else '',
        'ai_error': (ai or {}).get('error', ''),
        'online_error': online_error,
        'notes': notes,
    }