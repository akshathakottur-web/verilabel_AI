"""Small client for Open Food Facts (https://world.openfoodfacts.org), a free food database.

Everything here fails SOFT: if the internet is down the functions raise OffUnavailable and the
Alternatives box simply shows what it can without them. Answers are cached for a day.
Tests replace fetch_json() so they never touch the internet.
"""
import hashlib
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from django.core.cache import cache

from compliance.health import GRADE_ORDER, grade_from_values

BASE = 'https://world.openfoodfacts.org'
TIMEOUT_SECONDS = 12
logger = logging.getLogger(__name__)
last_error = ''          # why the last call failed (shown on the page and by check_online)
CACHE_SECONDS = 24 * 60 * 60
USER_AGENT = 'VerilabelAI/1.0 (student mini project; https://github.com/akshathakottur-web/verilabel_AI)'
FIELDS = 'code,product_name,brands,image_front_small_url,image_front_url,nutriscore_grade,nutriments,categories_tags'


class OffUnavailable(Exception):
    """The internet or Open Food Facts could not be reached."""


def fetch_json(url):
    """Returns the decoded JSON, or None when anything goes wrong (the reason goes to last_error).
    One more try after a second when the problem may be temporary."""
    global last_error
    for attempt in (1, 2):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as error:
            last_error = 'Open Food Facts answered HTTP %s.' % error.code
            if error.code < 500 and error.code != 429:
                break
        except ValueError:
            last_error = 'Open Food Facts did not send JSON (it may be busy).'
        except Exception as error:
            last_error = 'Could not reach Open Food Facts (%s).' % str(error)[:120]
        if attempt == 1:
            time.sleep(1)
    logger.warning('Open Food Facts call failed: %s', last_error)
    return None


def get_json(url):
    key = 'off:' + hashlib.sha1(url.encode('utf-8')).hexdigest()
    data = cache.get(key)
    if data is None:
        global last_error
        last_error = ''
        data = fetch_json(url)
        if data is None:
            raise OffUnavailable(last_error or 'No answer from Open Food Facts.')
        cache.set(key, data, CACHE_SECONDS)
    return data


def lookup_barcode(code):
    """The raw product dict for a barcode, or None if Open Food Facts does not know it."""
    data = get_json(f'{BASE}/api/v2/product/{urllib.parse.quote(str(code))}.json?fields={FIELDS}')
    if data.get('status') != 1:
        return None
    return data.get('product')


def search_category(tag, grade, page_size=24):
    """Popular Indian products of one category with one nutrition grade (a-e)."""
    params = [
        ('action', 'process'), ('json', '1'), ('page_size', str(page_size)),
        ('fields', FIELDS), ('sort_by', 'unique_scans_n'),
        ('tagtype_0', 'categories'), ('tag_contains_0', 'contains'), ('tag_0', tag),
        ('tagtype_1', 'countries'), ('tag_contains_1', 'contains'), ('tag_1', 'india'),
        ('tagtype_2', 'nutrition_grades'), ('tag_contains_2', 'contains'), ('tag_2', grade),
    ]
    data = get_json(f'{BASE}/cgi/search.pl?' + urllib.parse.urlencode(params))
    return data.get('products') or []


def search_name(query, page_size=3):
    """Indian products whose name matches the words (used to find a picture for a suggestion)."""
    params = [
        ('action', 'process'), ('json', '1'), ('search_simple', '1'), ('search_terms', query),
        ('page_size', str(page_size)), ('fields', FIELDS),
        ('tagtype_0', 'countries'), ('tag_contains_0', 'contains'), ('tag_0', 'india'),
    ]
    data = get_json(f'{BASE}/cgi/search.pl?' + urllib.parse.urlencode(params))
    return data.get('products') or []


def normalise(product):
    """One Open Food Facts product -> the small dict the page shows (or None if unusable)."""
    if not product:
        return None
    name = (product.get('product_name') or '').strip()
    if not name:
        return None
    n = product.get('nutriments') or {}

    def num(key):
        try:
            return float(n.get(key))
        except (TypeError, ValueError):
            return None

    energy = num('energy-kcal_100g')
    if energy is None and num('energy_100g') is not None:
        energy = num('energy_100g') / 4.184
    sodium = num('sodium_100g')
    health = grade_from_values(energy, num('sugars_100g'), num('saturated-fat_100g'),
                               None if sodium is None else sodium * 1000,
                               num('proteins_100g'), num('fiber_100g'))
    grade = health['grade'] if health else (product.get('nutriscore_grade') or '').upper()
    code = str(product.get('code') or '')
    return {
        'code': code,
        'name': name,
        'brand': (product.get('brands') or '').split(',')[0].strip(),
        'image_url': product.get('image_front_small_url') or product.get('image_front_url') or '',
        'grade': grade if grade in GRADE_ORDER else None,
        'url': f'https://world.openfoodfacts.org/product/{code}' if code else '',
        'categories': product.get('categories_tags') or [],
    }
