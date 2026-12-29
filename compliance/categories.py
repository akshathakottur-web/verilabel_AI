"""Product types (pickle, soup, noodles...). Used to suggest the SAME type of product."""
import re

# key, label, Open Food Facts category tag, words in the product NAME that point to it
CATEGORIES = [
    ('pickle', 'Pickles', 'en:pickles', ['pickle', 'pickles', 'achar', 'achaar']),
    ('noodles', 'Instant noodles', 'en:instant-noodles', ['noodle', 'noodles', 'maggi', 'ramen', 'vermicelli']),
    ('soup', 'Soups', 'en:soups', ['soup']),
    ('biscuits', 'Biscuits', 'en:biscuits', ['biscuit', 'biscuits', 'cookie', 'cookies', 'cracker',
                                            'crackers', 'marie', 'rusk']),
    ('namkeen', 'Namkeen and savoury snacks', 'en:salty-snacks',
     ['namkeen', 'bhujia', 'mixture', 'chivda', 'sev', 'chips', 'wafers', 'kurkure', 'puffs', 'nachos',
      'popcorn', 'haldiram', 'haldirams', 'all in one']),
    ('chocolate', 'Chocolates', 'en:chocolates', ['chocolate', 'chocolates', 'choco', 'cocoa']),
    ('juice', 'Fruit juices', 'en:fruit-juices', ['juice', 'nectar']),
    ('cereal', 'Breakfast cereals', 'en:breakfast-cereals', ['cereal', 'cornflakes', 'muesli', 'oats', 'granola']),
    ('sauce', 'Sauces', 'en:sauces', ['ketchup', 'sauce', 'mayonnaise', 'chutney']),
    ('spread', 'Spreads', 'en:spreads', ['jam', 'spread', 'peanut butter']),
    ('dairy', 'Dairy', 'en:dairy-products', ['milk', 'curd', 'yogurt', 'yoghurt', 'paneer', 'cheese', 'lassi']),
    ('ready', 'Ready-to-eat meals', 'en:meals', ['stew', 'curry', 'ready to eat', 'biryani', 'pulao', 'khichdi']),
    ('spices', 'Spices and masalas', 'en:spices', ['masala', 'spice', 'spices', 'garam']),
    ('oil', 'Cooking oils and ghee', 'en:vegetable-oils', ['oil', 'ghee']),
    ('grains', 'Rice, flour and pulses', 'en:cereals-and-their-products', ['rice', 'atta', 'flour', 'dal', 'pulses', 'poha']),
    ('tea', 'Tea and coffee', 'en:beverages', ['tea', 'coffee']),
    ('drinks', 'Soft drinks', 'en:beverages', ['cola', 'soda', 'energy drink', 'drink']),
    ('bakery', 'Bread and bakery', 'en:breads', ['bread', 'bun', 'cake', 'pastry']),
    ('sweets', 'Indian sweets', 'en:sweet-snacks', ['sweet', 'sweets', 'mithai', 'laddu', 'halwa', 'barfi']),
]
KEYS = [c[0] for c in CATEGORIES]


def guess_category(name):
    """(key, label, off_tag) from the words in the product NAME, or None."""
    low = ' ' + re.sub(r'[^a-z0-9 ]+', ' ', (name or '').lower()) + ' '
    for key, label, tag, words in CATEGORIES:
        if any(' ' + w + ' ' in low for w in words):
            return key, label, tag
    return None


def category_by_key(key):
    for entry in CATEGORIES:
        if entry[0] == key:
            return entry[0], entry[1], entry[2]
    return None
