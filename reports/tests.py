import shutil
import subprocess
import tempfile
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from scans.models import Scan

from . import off_client

WORSE = {'energy_kcal': 558, 'total_sugars_g': 2.25, 'saturated_fat_g': 15.33, 'sodium_mg': 587, 'protein_g': 15}
GOOD = {'energy_kcal': 300, 'total_sugars_g': 3, 'saturated_fat_g': 0.5, 'sodium_mg': 60, 'protein_g': 10}
HAS_PDFTOTEXT = shutil.which('pdftotext') is not None


def pdf_text(content):
    with tempfile.NamedTemporaryFile(suffix='.pdf') as handle:
        handle.write(content)
        handle.flush()
        return subprocess.run(['pdftotext', '-layout', handle.name, '-'], capture_output=True, text=True).stdout


def nutrition(values):
    return {'nutrition': {'found': True, 'value': values, 'confidence': 0.9}}


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.customer = User.objects.create_user(username='cust', password='x', name='Cust One', role='customer')
        self.inspector = User.objects.create_user(username='insp', password='x', name='Insp One', role='inspector')
        self.insp2 = User.objects.create_user(username='insp2', password='x', name='Insp Two', role='inspector')
        self.admin = User.objects.create_user(username='adm', password='x', name='Admin', role='admin')

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def make(self, owner, name, values=None, **extra):
        return Scan.objects.create(uploaded_by=owner, image='scans/%s.png' % name.replace(' ', '_'), status='done',
                                   product_name=name, score=extra.pop('score', 80), verdict='PARTIAL',
                                   compliance_result={'rules': [], 'score': 80, 'verdict': 'PARTIAL'},
                                   extracted_fields=nutrition(values) if values else {}, **extra)

    def verify(self, scan, inspector=None, decision='verified', comment='ok', when=None):
        scan.review_status, scan.review_decision = 'reviewed', decision
        scan.reviewed_by, scan.review_note = inspector or self.inspector, comment
        scan.reviewed_at = when or timezone.now()
        scan.save()


OFF_HEALTHY = {'status': 1, 'products': [
    {'code': '111', 'product_name': 'Roasted Makhana', 'brands': 'Wellness, Other', 'image_front_small_url': 'https://img/1.jpg',
     'nutriments': {'energy-kcal_100g': 300, 'sugars_100g': 3, 'saturated-fat_100g': 0.5, 'sodium_100g': 0.06, 'proteins_100g': 10}},
    {'code': '222', 'product_name': 'Fried Mixture', 'image_front_small_url': 'https://img/2.jpg',
     'nutriments': {'energy-kcal_100g': 560, 'sugars_100g': 2, 'saturated-fat_100g': 15, 'sodium_100g': 0.6}},
    {'code': '333', 'product_name': 'No Picture Snack', 'nutriments': {'energy-kcal_100g': 300, 'sugars_100g': 3, 'saturated-fat_100g': 0.5, 'sodium_100g': 0.06}},
    {'code': '444', 'product_name': '', 'image_front_small_url': 'https://img/4.jpg', 'nutriscore_grade': 'a'},
    {'code': '555', 'product_name': 'Grade Only Snack', 'image_front_url': 'https://img/5.jpg', 'nutriscore_grade': 'b'},
]}
OFF_PRODUCT = {'status': 1, 'product': {'code': '8901030824746', 'product_name': 'Haldirams All In One',
                                        'brands': 'Haldirams', 'image_front_small_url': 'https://img/own.jpg',
                                        'categories_tags': ['en:snacks', 'en:salty-snacks', 'en:namkeen']}}


def fake_fetch(url):
    if '/api/v2/product/' in url:
        return OFF_PRODUCT
    if 'cgi/search.pl' in url:
        return OFF_HEALTHY
    return None


@override_settings(ALTERNATIVES_ONLINE=True)
class AlternativesTests(Base):
    def test_barcode_identifies_the_product_and_online_alternatives_are_healthier_and_have_images(self):
        scan = self.make(self.customer, 'One', WORSE, barcode='8901030824746')
        with mock.patch.object(off_client, 'fetch_json', side_effect=fake_fetch):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        self.assertEqual(data['identified']['source'], 'barcode')
        self.assertEqual(data['identified']['name'], 'Haldirams All In One')
        self.assertEqual(data['your_grade']['grade'], 'E')
        names = [h['name'] for h in data['healthier']]
        self.assertIn('Roasted Makhana', names)
        self.assertIn('Grade Only Snack', names)
        self.assertNotIn('No Picture Snack', names)        # no picture, not shown
        self.assertNotIn('', names)                          # no name, not shown
        self.assertTrue(all(h['image_url'] and h['grade'] and h['url'] for h in data['healthier']))
        self.assertEqual(len(names), len(set(names)))        # no duplicates
        makhana = next(h for h in data['healthier'] if h['name'] == 'Roasted Makhana')
        self.assertEqual(makhana['brand'], 'Wellness')
        self.assertIn('yours: E', makhana['why'])
        grades = [h['grade'] for h in data['healthier']]
        self.assertEqual(grades, sorted(grades))             # best grade first

    def test_without_barcode_the_product_name_gives_the_category(self):
        scan = self.make(self.customer, "Haldiram's All In One", WORSE)
        with mock.patch.object(off_client, 'fetch_json', side_effect=fake_fetch):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        self.assertEqual(data['category']['key'], 'namkeen')
        self.assertTrue(data['healthier'])

    def test_unknown_product_type_asks_for_a_corrected_name(self):
        scan = self.make(self.customer, 'One', WORSE)
        with mock.patch.object(off_client, 'fetch_json', side_effect=fake_fetch):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        self.assertEqual(data['healthier'], [])
        self.assertTrue(any('product name' in n for n in data['notes']))

    def test_no_internet_still_shows_verified_products_and_says_so(self):
        scan = self.make(self.customer, "Haldiram's All In One", WORSE)
        good = self.make(self.insp2, 'Baked Namkeen Mix', GOOD)
        self.verify(good)
        with mock.patch.object(off_client, 'fetch_json', return_value=None):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        self.assertEqual(data['healthier'], [])
        self.assertTrue(any('could not be loaded' in n for n in data['notes']))
        self.assertTrue(data['online_error'])                  # the reason is passed on to the page
        self.assertEqual([v['name'] for v in data['verified']], ['Baked Namkeen Mix'])

    def test_verified_products_have_images_grade_and_only_same_type_is_suggested(self):
        scan = self.make(self.customer, "Haldiram's All In One", WORSE)
        same = self.make(self.insp2, 'Baked Namkeen Mix', GOOD)
        other_type = self.make(self.insp2, 'Orange Juice', GOOD)
        not_verified = self.make(self.insp2, 'Bad Namkeen Chips', GOOD)
        unreviewed = self.make(self.insp2, 'Plain Namkeen Sev', GOOD)
        for s in (same, other_type):
            self.verify(s)
        self.verify(not_verified, decision='not_verified', comment='no date')
        with override_settings(ALTERNATIVES_ONLINE=False):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        verified = data['verified']
        self.assertEqual([v['name'] for v in verified], ['Baked Namkeen Mix'])
        card = verified[0]
        self.assertTrue(card['image_url'].endswith('.png'))
        self.assertEqual(card['grade'], 'A')
        self.assertEqual(card['verified_by'], 'Insp One')
        self.assertIn('yours: E', card['why'])
        self.assertNotIn(unreviewed.id, [v['scan_id'] for v in verified])

    def test_the_product_itself_is_never_suggested(self):
        scan = self.make(self.customer, 'Namkeen Mix', GOOD)
        self.verify(scan)
        with override_settings(ALTERNATIVES_ONLINE=False):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        self.assertEqual(data['verified'], [])

    def test_only_owner_inspector_or_admin_and_only_finished_scans(self):
        scan = self.make(self.customer, 'Namkeen Mix', GOOD)
        other = User.objects.create_user(username='c2', password='x', name='C2', role='customer')
        self.assertEqual(self.client_for(other).get('/api/scans/%d/alternatives/' % scan.id).status_code, 404)
        busy = Scan.objects.create(uploaded_by=self.customer, image='scans/b.png', status='processing')
        self.assertEqual(self.client_for(self.customer).get('/api/scans/%d/alternatives/' % busy.id).status_code, 400)


class DailyReportTests(Base):
    def test_summary_counts_only_this_inspectors_reviews_of_the_day(self):
        a, b, c = (self.make(self.customer, n) for n in ('A', 'B', 'C'))
        own = self.make(self.inspector, 'Own')
        self.verify(a)
        self.verify(b, decision='not_verified', comment='no date')
        self.verify(own)
        self.verify(c, inspector=self.insp2)                                   # someone else's review
        old = self.make(self.customer, 'Old')
        self.verify(old, when=timezone.now() - timedelta(days=3))              # another day
        waiting = self.make(self.customer, 'Waiting')
        data = self.client_for(self.inspector).get('/api/inspector/summary/').json()
        self.assertEqual((data['reviewed'], data['verified'], data['not_verified']), (3, 2, 1))
        self.assertEqual((data['customer_products'], data['own_checks']), (2, 1))
        self.assertEqual(data['waiting_for_review'], 1)                        # only 'Waiting' is still unreviewed
        self.assertEqual(data['date'], timezone.localdate().isoformat())

    def test_summary_for_a_chosen_day(self):
        s = self.make(self.customer, 'Old')
        when = timezone.now() - timedelta(days=3)
        self.verify(s, when=when)
        day = timezone.localtime(when).date().isoformat()
        data = self.client_for(self.inspector).get('/api/inspector/summary/?date=' + day).json()
        self.assertEqual(data['reviewed'], 1)
        self.assertEqual(self.client_for(self.inspector).get('/api/inspector/summary/?date=31-12-2026').status_code, 400)

    def test_report_is_a_pdf_and_lists_products_with_tick_and_dot(self):
        a, b = self.make(self.customer, 'Crunchy Oat Cookies'), self.make(self.customer, 'Spicy Namkeen')
        self.verify(a, comment='Label complete.')
        self.verify(b, decision='not_verified', comment='Expiry date missing')
        r = self.client_for(self.inspector).get('/api/inspector/report/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r.content.startswith(b'%PDF'))
        self.assertIn('verilabel-daily-report-%s.pdf' % timezone.localdate().isoformat(), r['Content-Disposition'])
        if HAS_PDFTOTEXT:
            text = pdf_text(r.content)
            for expected in ('Daily Inspection Report', 'Insp One', 'Crunchy Oat Cookies', 'Spicy Namkeen',
                             'Verified', 'Not verified', 'Expiry date missing', 'Label complete.', 'Customer: Cust One'):
                self.assertIn(expected, text)

    def test_empty_day_report_still_downloads(self):
        r = self.client_for(self.inspector).get('/api/inspector/report/')
        self.assertEqual(r.status_code, 200)
        if HAS_PDFTOTEXT:
            self.assertIn('No product was reviewed on this day', pdf_text(r.content))

    def test_other_inspectors_reviews_are_not_in_my_report_but_admin_sees_all(self):
        mine, theirs = self.make(self.customer, 'Mine Only'), self.make(self.customer, 'Theirs Only')
        self.verify(mine)
        self.verify(theirs, inspector=self.insp2)
        if HAS_PDFTOTEXT:
            text = pdf_text(self.client_for(self.inspector).get('/api/inspector/report/').content)
            self.assertIn('Mine Only', text)
            self.assertNotIn('Theirs Only', text)
            admin_text = pdf_text(self.client_for(self.admin).get('/api/inspector/report/').content)
            self.assertIn('Mine Only', admin_text)
            self.assertIn('Theirs Only', admin_text)

    def test_customers_cannot_use_the_inspector_report(self):
        c = self.client_for(self.customer)
        self.assertEqual(c.get('/api/inspector/report/').status_code, 403)
        self.assertEqual(c.get('/api/inspector/summary/').status_code, 403)
        self.assertEqual(APIClient().get('/api/inspector/report/').status_code, 401)

    def test_bad_date_is_refused(self):
        self.assertEqual(self.client_for(self.inspector).get('/api/inspector/report/?date=yesterday').status_code, 400)


class ProductReportTests(Base):
    def test_product_pdf_shows_the_review_and_both_comments(self):
        scan = self.make(self.customer, 'Crunchy Oat Cookies', GOOD, customer_comment='My kids like it.')
        self.verify(scan, comment='Matches the pack.')
        r = self.client_for(self.customer).get('/api/scans/%d/report/' % scan.id)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b'%PDF'))
        if HAS_PDFTOTEXT:
            text = pdf_text(r.content)
            for expected in ('Crunchy Oat Cookies', 'Inspector review', 'Verified', 'Matches the pack.',
                             'My kids like it.', 'Nutrition grade: A'):
                self.assertIn(expected, text)

    def test_unreviewed_product_says_so(self):
        scan = self.make(self.customer, 'Plain Rusk', GOOD)
        r = self.client_for(self.customer).get('/api/scans/%d/report/' % scan.id)
        if HAS_PDFTOTEXT:
            self.assertIn('Not reviewed yet', pdf_text(r.content))


from pipeline import groq_client  # noqa: E402

GROQ = dict(GROQ_ENABLED=True, GROQ_API_KEY='test-key', GROQ_MODEL='qwen/qwen3.8-27b')
AI_ANSWER = {'suggestions': [
    {'name': 'Aashirvaad Low Oil Mango Pickle', 'brand': 'Aashirvaad', 'why': 'Less oil and salt.',
     'search_query': 'low oil mango pickle', 'same_type': True},
    {'name': 'Plain Fruit Jam', 'brand': 'X', 'why': 'Sweet.', 'search_query': 'jam', 'same_type': False},
    {'name': 'Aashirvaad Low Oil Mango Pickle', 'brand': 'Aashirvaad', 'why': 'dup', 'search_query': 'x', 'same_type': True},
    {'name': 'Tasty Mango Pickle', 'brand': 'T', 'why': 'the product itself', 'search_query': 'x', 'same_type': True},
    {'name': 'Homestyle Lemon Pickle', 'brand': 'Home', 'why': 'Fewer additives.', 'search_query': 'lemon pickle & more', 'same_type': 'true'},
    {'name': '', 'same_type': True},
]}


def fake_image_fetch(url):
    if 'search.pl' in url and 'search_terms' in url:
        return {'products': [{'code': '9', 'product_name': 'Aashirvaad Mango Pickle', 'image_front_small_url': 'https://img/a.jpg'}]}
    return None


@override_settings(ALTERNATIVES_ONLINE=True, **GROQ)
class AiSuggestionTests(Base):
    def make_pickle(self):
        return self.make(self.customer, 'Tasty Mango Pickle', WORSE, category='pickle',
                         ai_analysis={'available': True, 'brand': 'Tasty'})

    def ask(self, scan, chat=None, fetch=fake_image_fetch):
        chat = chat or mock.Mock(return_value=AI_ANSWER)
        with mock.patch.object(groq_client, 'chat_json', chat), mock.patch.object(off_client, 'fetch_json', side_effect=fetch):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        return data, chat

    def test_same_type_suggestions_with_shop_links_and_pictures(self):
        data, chat = self.ask(self.make_pickle())
        names = [s['name'] for s in data['ai_suggestions']]
        self.assertEqual(names, ['Aashirvaad Low Oil Mango Pickle', 'Homestyle Lemon Pickle'])   # wrong type, duplicate, itself, empty: dropped
        first = data['ai_suggestions'][0]
        self.assertEqual(first['source'], 'ai')
        self.assertEqual(first['image_url'], 'https://img/a.jpg')
        labels = [l['label'] for l in first['links']]
        self.assertEqual(labels, ['Amazon.in', 'BigBasket', 'Flipkart'])
        self.assertTrue(first['links'][0]['url'].startswith('https://www.amazon.in/s?k=low+oil+mango+pickle'))
        lemon = data['ai_suggestions'][1]
        self.assertIn('lemon+pickle+%26+more', lemon['links'][0]['url'])        # special characters are encoded
        self.assertEqual(lemon['image_url'], '')                                # no picture found: the card still works
        self.assertIn('Prices and stock are not checked', data['ai_note'])

    def test_the_question_to_the_ai_names_the_type_and_the_product(self):
        data, chat = self.ask(self.make_pickle())
        prompt = chat.call_args[0][0][1]['content']
        self.assertIn('Pickles', prompt)
        self.assertIn('SAME TYPE', prompt)
        self.assertIn('Tasty Mango Pickle', prompt)
        self.assertEqual(data['category']['key'], 'pickle')

    def test_a_soup_gets_soup_in_the_question(self):
        scan = self.make(self.customer, 'Knorr Chicken Soup', WORSE, category='soup')
        data, chat = self.ask(scan)
        self.assertIn('Soups', chat.call_args[0][0][1]['content'])

    def test_answers_are_cached(self):
        scan = self.make_pickle()
        chat = mock.Mock(return_value=AI_ANSWER)
        self.ask(scan, chat)
        self.ask(scan, chat)
        self.assertEqual(chat.call_count, 1)

    def test_when_groq_fails_the_rest_of_the_box_still_works(self):
        scan = self.make_pickle()
        good = self.make(self.insp2, 'Baked Mango Pickle', GOOD, category='pickle')
        self.verify(good)
        chat = mock.Mock(side_effect=groq_client.GroqUnavailable('Groq answered HTTP 429: slow down', status=429))
        data, _ = self.ask(scan, chat)
        self.assertEqual(data['ai_suggestions'], [])
        self.assertIn('could not be loaded', data['ai_note'])
        self.assertIn('too many requests', data['ai_error'])           # the page can show WHY
        self.assertIn('HTTP 429', data['ai_error'])
        self.assertEqual([v['name'] for v in data['verified']], ['Baked Mango Pickle'])

    @override_settings(GROQ_ENABLED=False)
    def test_without_groq_there_is_no_ai_section(self):
        data, chat = self.ask(self.make_pickle())
        self.assertEqual((data['ai_suggestions'], data['ai_note']), ([], ''))
        chat.assert_not_called()

    def test_ai_chosen_type_beats_a_name_guess_for_verified_products(self):
        scan = self.make(self.customer, 'Mango Delight', WORSE, category='pickle')      # the name alone says nothing
        good = self.make(self.insp2, 'Lime Treat', GOOD, category='pickle')
        other = self.make(self.insp2, 'Tomato Soup Mix', GOOD, category='soup')
        self.verify(good)
        self.verify(other)
        data, _ = self.ask(scan)
        self.assertEqual([v['name'] for v in data['verified']], ['Lime Treat'])


class OnlineProblemsAreExplained(Base):
    @override_settings(ALTERNATIVES_ONLINE=True)
    def test_open_food_facts_problem_is_reported_with_its_reason(self):
        scan = self.make(self.customer, "Haldiram's All In One", WORSE)
        def broken(url):
            off_client.last_error = 'Could not reach Open Food Facts (timed out).'
            return None
        with mock.patch.object(off_client, 'fetch_json', side_effect=broken):
            data = self.client_for(self.customer).get('/api/scans/%d/alternatives/' % scan.id).json()
        self.assertIn('could not be loaded', ' '.join(data['notes']))
        self.assertIn('timed out', data['online_error'])
        self.assertEqual(data['ai_error'], '')

    def test_fetch_json_records_why_it_failed(self):
        import io
        import urllib.error
        cases = [
            (urllib.error.URLError('no route to host'), 'Could not reach'),
            (urllib.error.HTTPError('u', 403, 'Forbidden', {}, io.BytesIO(b'')), 'HTTP 403'),
        ]
        for error, expected in cases:
            with mock.patch('urllib.request.urlopen', side_effect=error), mock.patch.object(off_client.time, 'sleep'):
                self.assertIsNone(off_client.fetch_json('https://example.test/x'))
            self.assertIn(expected, off_client.last_error)

    def test_a_page_that_is_not_json_is_explained(self):
        import io
        class Reply(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        with mock.patch('urllib.request.urlopen', return_value=Reply(b'<html>busy</html>')), mock.patch.object(off_client.time, 'sleep'):
            self.assertIsNone(off_client.fetch_json('https://example.test/x'))
        self.assertIn('did not send JSON', off_client.last_error)

    def test_a_temporary_failure_is_tried_once_more(self):
        import io
        import urllib.error
        class Reply(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        outcomes = [urllib.error.URLError('blip'), Reply(b'{"ok": 1}')]
        def fake(request, timeout=0):
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        with mock.patch('urllib.request.urlopen', side_effect=fake), mock.patch.object(off_client.time, 'sleep'):
            self.assertEqual(off_client.fetch_json('https://example.test/x'), {'ok': 1})


class CheckOnlineCommand(Base):
    def run_command(self):
        import io
        from django.core.management import call_command
        out = io.StringIO()
        call_command('check_online', stdout=out)
        return out.getvalue()

    @override_settings(GROQ_ENABLED=False, GROQ_API_KEY='')
    def test_without_a_key_it_says_how_to_fix_it(self):
        with mock.patch.object(off_client, 'fetch_json', return_value=None):
            text = self.run_command()
        self.assertIn('key: MISSING', text)
        self.assertIn('Put GROQ_API_KEY', text)
        self.assertIn('FAILED', text)

    @override_settings(**GROQ)
    def test_everything_working_is_reported_ok(self):
        def fake_chat(messages, max_tokens=1200):
            text = messages[-1]['content']
            return AI_ANSWER if 'SAME TYPE' in text else {'ok': True}
        with mock.patch.object(groq_client, 'chat_json', side_effect=fake_chat), \
                mock.patch.object(off_client, 'fetch_json', side_effect=fake_fetch):
            text = self.run_command()
        self.assertNotIn('FAILED', text)
        self.assertIn('same-type soup suggestions', text)
        self.assertIn('product lookup by barcode', text)

    @override_settings(**GROQ)
    def test_a_wrong_key_is_explained_and_the_command_does_not_crash(self):
        err = groq_client.GroqUnavailable('Groq answered HTTP 401: invalid key', status=401)
        with mock.patch.object(groq_client, 'chat_json', side_effect=err), mock.patch.object(off_client, 'fetch_json', return_value=None):
            text = self.run_command()
        self.assertIn('did not accept the API key', text)
        self.assertIn('technical detail', text)
