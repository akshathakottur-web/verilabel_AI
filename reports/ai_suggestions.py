"""AI product suggestions: "you scanned a pickle, here are healthier PICKLES".

The AI model (Groq) suggests products from its own knowledge of what is sold in India. It cannot
browse Amazon, so we do not pretend to show live listings or prices: every card has search links
(Amazon.in, BigBasket, Flipkart) and the page says so. A picture is looked up in Open Food Facts
when it can be found.
"""
import hashlib
import logging
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.cache import cache

from pipeline import groq_client

from . import off_client

logger = logging.getLogger(__name__)
MAX_ITEMS = 6
CACHE_SECONDS = 6 * 60 * 60
IMAGE_LOOKUP_SECONDS = 10
NOTE = ('Suggested by an AI model from what it knows about products sold in India. Prices and stock '
        'are not checked: open a search link to see real listings, and read the label before you buy.')
SHOPS = [('Amazon.in', 'https://www.amazon.in/s?k='),
         ('BigBasket', 'https://www.bigbasket.com/ps/?q='),
         ('Flipkart', 'https://www.flipkart.com/search?q=')]


def squash(text):
    return re.sub(r'[^a-z0-9]+', ' ', str(text or '').lower()).strip()


def shop_links(query):
    quoted = urllib.parse.quote_plus(query)
    return [{'label': label, 'url': base + quoted} for label, base in SHOPS]


def nutrition_text(fields):
    nutrition = (fields or {}).get('nutrition') or {}
    values = nutrition.get('value') if nutrition.get('found') else None
    if not isinstance(values, dict):
        return 'not read'
    return ', '.join('%s %s' % (k, v) for k, v in values.items())


def build_messages(name, brand, category_label, nutrition, grade):
    prompt = (
        'A customer in India scanned this packaged food product:\n'
        '- name: %s\n- brand: %s\n- type of product: %s\n- nutrition per 100 g: %s\n- our nutrition grade '
        '(A best, E worst): %s\n\n'
        'Suggest up to %d REAL products that are sold in India, of the SAME TYPE (%s), that are likely '
        'healthier: for example less salt, sugar, saturated fat or oil, fewer additives, or simpler ingredients. '
        'A pickle must be answered with pickles, a soup with soups, and so on. Only name products you are '
        'confident really exist. If you are not sure of any, return an empty list.\n'
        'Answer with ONE JSON object only: {"suggestions": [{"name": "brand + product", "brand": "...", '
        '"why": "one short sentence", "search_query": "what to type in a shop search", '
        '"same_type": true or false}]}'
        % (name or 'unknown', brand or 'unknown', category_label, nutrition, grade or 'unknown', MAX_ITEMS,
           category_label))
    return [
        {'role': 'system', 'content': 'You are a careful grocery shopping assistant for India. Reply with valid JSON only.'},
        {'role': 'user', 'content': prompt},
    ]


def clean(raw, own_name):
    items, seen = [], {squash(own_name)}
    entries = raw.get('suggestions') if isinstance(raw, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        name = ' '.join(str(entry.get('name') or '').split())[:100]
        same_type = entry.get('same_type')
        if isinstance(same_type, str):
            same_type = same_type.strip().lower() == 'true'
        if len(name) < 3 or same_type is not True or squash(name) in seen:
            continue
        seen.add(squash(name))
        query = ' '.join(str(entry.get('search_query') or name).split())[:100]
        items.append({
            'name': name,
            'brand': ' '.join(str(entry.get('brand') or '').split())[:60],
            'why': ' '.join(str(entry.get('why') or '').split())[:160],
            'source': 'ai',
            'image_url': '',
            'links': shop_links(query),
        })
        if len(items) == MAX_ITEMS:
            break
    return items


def find_image(item):
    """A product picture from Open Food Facts, if one clearly belongs to this product."""
    wanted = {w for w in squash(item['name']).split() if len(w) >= 3}
    try:
        for raw in off_client.search_name(item['name']):
            found = off_client.normalise(raw)
            if not found or not found['image_url']:
                continue
            have = {w for w in squash(found['name']).split() if len(w) >= 3}
            # Most of the words must match: sharing only "pickle" does not make it the same product.
            if wanted and have and len(wanted & have) / min(len(wanted), len(have)) >= 0.6:
                return found['image_url']
    except off_client.OffUnavailable:
        pass
    except Exception:
        pass
    return ''


def attach_images(items):
    if not items or not getattr(settings, 'ALTERNATIVES_ONLINE', True):
        return
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for item, image in zip(items, pool.map(find_image, items, timeout=IMAGE_LOOKUP_SECONDS)):
                item['image_url'] = image
    except Exception:
        pass            # pictures are a bonus; the cards work without them


def suggest(scan, category, current):
    """None when the AI model is off; otherwise {"items": [...], "note": "..."}."""
    if not groq_client.is_enabled():
        return None
    label = category[1] if category else 'the same type of food product'
    grade = current['grade'] if current else None
    raw_key = '%s|%s|%s|%s' % (scan.id, squash(scan.product_name), category[0] if category else '-', grade)
    key = 'aisug:' + hashlib.sha1(raw_key.encode('utf-8')).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    analysis = scan.ai_analysis or {}
    messages = build_messages(scan.product_name, analysis.get('brand'), label,
                              nutrition_text(scan.extracted_fields), grade)
    try:
        items = clean(groq_client.chat_json(messages, max_tokens=1400), scan.product_name)
    except groq_client.GroqUnavailable as error:
        logger.warning('AI suggestions failed: %s', error)
        return {'items': [], 'note': 'AI suggestions could not be loaded right now.',
                'error': '%s (%s)' % (error.friendly, str(error)[:160])}
    attach_images(items)
    result = {'items': items, 'note': NOTE if items else 'The AI model had no confident suggestion for this product.'}
    cache.set(key, result, CACHE_SECONDS)
    return result
