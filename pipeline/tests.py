import base64
import io
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import User
from compliance.extraction import extract_fields
from pipeline import ai_assist, groq_client
from pipeline.groq_client import GroqUnavailable
from scans.models import Scan

GROQ = dict(GROQ_ENABLED=True, GROQ_API_KEY='test-key', GROQ_MODEL='qwen/qwen3.8-27b', GROQ_SEND_IMAGES=True)


def answer(obj):
    return {'choices': [{'message': {'content': json.dumps(obj)}}]}


def line(text, x=10, y=10, w=200, h=20, conf=0.9):
    return {'text': text, 'box': [x, y, x + w, y + h], 'confidence': conf, 'language': 'en'}


def vision(lines=(), detections=()):
    return {'image_quality': {'status': 'ok'}, 'detections': list(detections), 'ocr_lines': list(lines)}


def png():
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), (200, 30, 30)).save(buffer, 'PNG')
    return buffer.getvalue()


@override_settings(**GROQ)
class GroqClientTests(SimpleTestCase):
    def test_parse_json_ignores_code_fences_words_and_think_blocks(self):
        text = '<think>hmm</think>Sure!\n```json\n{"is_food": true}\n```'
        self.assertEqual(groq_client.parse_json(text), {'is_food': True})

    def test_parse_json_without_json_fails_softly(self):
        with self.assertRaises(GroqUnavailable):
            groq_client.parse_json('I cannot help with that.')
        with self.assertRaises(GroqUnavailable):
            groq_client.parse_json('{broken json')

    def test_request_uses_json_mode_and_instruct_mode_for_qwen(self):
        with mock.patch.object(groq_client, 'post_json', return_value=answer({'a': 1})) as post:
            self.assertEqual(groq_client.chat_json([{'role': 'user', 'content': 'hi JSON'}]), {'a': 1})
        payload = post.call_args[0][0]
        self.assertEqual(payload['model'], 'qwen/qwen3.8-27b')
        self.assertEqual(payload['response_format'], {'type': 'json_object'})
        self.assertEqual(payload['reasoning_effort'], 'none')
        self.assertEqual(payload['reasoning_format'], 'hidden')

    @override_settings(GROQ_MODEL='openai/gpt-oss-20b')
    def test_other_models_get_no_reasoning_options(self):
        with mock.patch.object(groq_client, 'post_json', return_value=answer({'a': 1})) as post:
            groq_client.chat_json([])
        self.assertNotIn('reasoning_effort', post.call_args[0][0])

    def test_a_400_about_reasoning_is_retried_without_the_options(self):
        calls = []
        def fake(payload):
            calls.append(dict(payload))
            if 'reasoning_effort' in payload:
                raise GroqUnavailable('Groq answered HTTP 400: unknown parameter reasoning_effort', status=400)
            return answer({'ok': True})
        with mock.patch.object(groq_client, 'post_json', side_effect=fake):
            self.assertEqual(groq_client.chat_json([]), {'ok': True})
        self.assertEqual(len(calls), 2)
        self.assertNotIn('reasoning_effort', calls[1])

    def test_too_many_requests_waits_then_tries_once_more(self):
        calls = []
        def fake(payload):
            calls.append(1)
            if len(calls) == 1:
                raise GroqUnavailable('Groq answered HTTP 429: rate limit', status=429, retry_after=2)
            return answer({'ok': True})
        with mock.patch.object(groq_client, 'post_json', side_effect=fake), \
                mock.patch.object(groq_client.time, 'sleep') as sleep:
            self.assertEqual(groq_client.chat_json([]), {'ok': True})
        self.assertEqual(len(calls), 2)
        sleep.assert_called_once_with(2)

    def test_it_never_waits_longer_than_eight_seconds_and_only_retries_once(self):
        err = GroqUnavailable('HTTP 429', status=429, retry_after=60)
        with mock.patch.object(groq_client, 'post_json', side_effect=err) as post, \
                mock.patch.object(groq_client.time, 'sleep') as sleep:
            with self.assertRaises(GroqUnavailable):
                groq_client.chat_json([])
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(8)

    def test_a_wrong_key_is_not_retried_and_the_reason_is_friendly(self):
        err = GroqUnavailable('Groq answered HTTP 401', status=401)
        with mock.patch.object(groq_client, 'post_json', side_effect=err) as post:
            with self.assertRaises(GroqUnavailable) as caught:
                groq_client.chat_json([])
        self.assertEqual(post.call_count, 1)
        self.assertIn('API key', caught.exception.friendly)

    def test_friendly_reasons(self):
        self.assertIn('too many requests', GroqUnavailable('x', status=429).friendly)
        self.assertIn('GROQ_MODEL', GroqUnavailable('x', status=404).friendly)
        self.assertIn('problems', GroqUnavailable('x', status=503).friendly)
        self.assertIn('Could not reach', GroqUnavailable('Could not reach Groq: timed out').friendly)
        self.assertIn('could not be used', GroqUnavailable('The AI answer did not contain JSON.').friendly)

    def test_other_errors_are_raised(self):
        with mock.patch.object(groq_client, 'post_json', side_effect=GroqUnavailable('HTTP 401', status=401)):
            with self.assertRaises(GroqUnavailable):
                groq_client.chat_json([])
        with mock.patch.object(groq_client, 'post_json', return_value={'weird': 1}):
            with self.assertRaises(GroqUnavailable):
                groq_client.chat_json([])

    def test_enabled_needs_switch_and_key(self):
        self.assertTrue(groq_client.is_enabled())
        with override_settings(GROQ_ENABLED=False):
            self.assertFalse(groq_client.is_enabled())
        with override_settings(GROQ_API_KEY=''):
            self.assertFalse(groq_client.is_enabled())

    def test_photos_are_shrunk_and_limited_to_five(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for i in range(7):
                p = Path(folder) / ('p%d.png' % i)
                Image.new('RGB', (3000, 2000), (i * 30, 90, 90)).save(p)
                paths.append(str(p))
            paths.append(str(Path(folder) / 'missing.png'))
            parts = groq_client.image_parts(paths)
        self.assertEqual(len(parts), 5)
        url = parts[0]['image_url']['url']
        self.assertTrue(url.startswith('data:image/jpeg;base64,'))
        size = Image.open(io.BytesIO(base64.b64decode(url.split(',', 1)[1]))).size
        self.assertLessEqual(max(size), 1280)


class AiAnswerCleaning(SimpleTestCase):
    def test_normalise_fixes_types_and_unknown_values(self):
        clean = ai_assist.normalise({
            'is_food': 'true', 'food_confidence': '0.9', 'reason': 'x' * 500, 'product_name': "  Mango   Pickle ",
            'category': 'PICKLE', 'fields': {'net_quantity': {'value': '42 g', 'evidence': 'NET 42 g'},
                                             'colour': {'value': 'red', 'evidence': 'red'},
                                             'expiry_date': {'value': '', 'evidence': 'x'}}})
        self.assertIs(clean['is_food'], True)
        self.assertEqual(clean['food_confidence'], 0.9)
        self.assertEqual(len(clean['reason']), 300)
        self.assertEqual(clean['product_name'], 'Mango Pickle')
        self.assertEqual(clean['category'], 'pickle')
        self.assertEqual(list(clean['fields']), ['net_quantity'])      # unknown field + empty value dropped

    def test_unknown_category_becomes_other_and_bad_answers_are_refused(self):
        self.assertEqual(ai_assist.normalise({'category': 'furniture'})['category'], 'other')
        with self.assertRaises(GroqUnavailable):
            ai_assist.normalise(['not', 'a', 'dict'])

    def test_evidence_must_be_in_the_ocr_text(self):
        text = 'NET CONTENTS : 42 g\nBest before 6 months'
        self.assertTrue(ai_assist.in_ocr_text('net contents 42 g', text))
        self.assertTrue(ai_assist.in_ocr_text('NET CONTENT5 : 42 g', text))     # a small OCR slip
        self.assertFalse(ai_assist.in_ocr_text('NET WEIGHT 500 g', text))
        self.assertFalse(ai_assist.in_ocr_text('42', text))                     # too short to prove anything

    def test_name_must_share_a_real_word_with_the_ocr_text(self):
        self.assertTrue(ai_assist.name_is_grounded("Haldiram's All In One", 'Haldirams\nSEALED FOR RICH TASTE'))
        self.assertFalse(ai_assist.name_is_grounded('Invented Brand Chips', 'something else entirely'))


@override_settings(**GROQ)
class NotFoodDecision(SimpleTestCase):
    def test_needs_a_confident_no_and_almost_nothing_found_by_yolo_and_ocr(self):
        analysis = {'is_food': False, 'food_confidence': 0.95}
        empty = [vision()]
        self.assertTrue(ai_assist.is_clearly_not_food(analysis, empty, {}))
        self.assertFalse(ai_assist.is_clearly_not_food({'is_food': False, 'food_confidence': 0.5}, empty, {}))
        self.assertFalse(ai_assist.is_clearly_not_food({'is_food': True, 'food_confidence': 0.99}, empty, {}))

    def test_yolo_and_ocr_can_overrule_the_ai(self):
        analysis = {'is_food': False, 'food_confidence': 0.95}
        label = [vision(detections=[{'class': 'nutrition_table', 'confidence': 0.9, 'box': [0, 0, 1, 1]},
                                    {'class': 'ingredients', 'confidence': 0.8, 'box': [0, 0, 1, 1]}])]
        self.assertFalse(ai_assist.is_clearly_not_food(analysis, label, {}))
        fields = {'ingredients': {'found': True}, 'nutrition': {'found': True}}
        self.assertFalse(ai_assist.is_clearly_not_food(analysis, [vision()], fields))


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.customer = User.objects.create_user(username='cust', password='x', name='Cust', role='customer')
        self.client = APIClient()
        self.client.force_authenticate(self.customer)

    def run_scan(self, vision_result, groq_answer=None, groq_error=None, photos=1):
        sent = []
        def fake_chat(messages, max_tokens=1200):
            sent.append(messages)
            if groq_error:
                raise groq_error
            return groq_answer
        files = [SimpleUploadedFile('p%d.png' % i, png(), 'image/png') for i in range(photos)]
        with mock.patch('pipeline.tasks.get_vision_result', return_value=vision_result), \
                mock.patch.object(groq_client, 'chat_json', side_effect=fake_chat):
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post('/api/scans/', {'images': files}, format='multipart')
        scan_id = r.json()['scan_id']
        return self.client.get('/api/scans/%d/' % scan_id).json(), sent


@override_settings(**GROQ)
class AiInThePipeline(Base):
    def test_not_food_photo_gets_its_own_status_and_no_score(self):
        data, sent = self.run_scan(vision(), {'is_food': False, 'food_confidence': 0.97, 'reason': 'A shoe.',
                                              'product_name': '', 'category': 'other'})
        self.assertEqual(data['status'], 'not_food')
        self.assertIsNone(data['score'])
        self.assertEqual(data['ai']['reason'], 'A shoe.')
        self.assertTrue(data['ai']['is_food'] is False)
        review = APIClient()
        inspector = User.objects.create_user(username='i', password='x', name='I', role='inspector')
        review.force_authenticate(inspector)
        r = review.post('/api/inspector/scans/%d/review/' % data['scan_id'], {'decision': 'verified'}, format='json')
        self.assertEqual(r.status_code, 400)             # a non-food scan can never be verified

    def test_the_prompt_contains_what_yolo_and_ocr_found_and_the_photos(self):
        v = vision([line('Mango Pickle 500 g')], [{'class': 'ingredients', 'confidence': 0.9, 'box': [0, 0, 1, 1]}])
        data, sent = self.run_scan(v, {'is_food': True, 'food_confidence': 0.9, 'category': 'pickle'})
        content = sent[0][1]['content']
        self.assertIn('Mango Pickle 500 g', content[0]['text'])
        self.assertIn('ingredients: 1', content[0]['text'])
        self.assertEqual(content[1]['type'], 'image_url')

    @override_settings(GROQ_SEND_IMAGES=False)
    def test_text_only_mode_never_sends_photos(self):
        data, sent = self.run_scan(vision([line('Mango Pickle')]), {'is_food': True, 'food_confidence': 0.9})
        self.assertEqual(len(sent[0][1]['content']), 1)

    def test_ai_overruled_when_the_label_items_are_clearly_there(self):
        sample = json.loads((Path(settings.BASE_DIR) / 'mocks' / 'vision_result_sample.json').read_text(encoding='utf-8'))
        data, sent = self.run_scan(sample, {'is_food': False, 'food_confidence': 0.99, 'reason': 'Looks odd.'})
        self.assertEqual(data['status'], 'done')
        self.assertTrue(any('doubted' in n for n in data['ai']['notes']))

    def test_name_and_type_come_from_the_ai_when_grounded_in_the_text(self):
        v = vision([line('Haldirams', 10, 10, 300, 60), line('SEALED FOR RICH TASTE', 10, 90)])
        data, _ = self.run_scan(v, {'is_food': True, 'food_confidence': 0.93, 'product_name': "Haldiram's All In One",
                                    'brand': "Haldiram's", 'category': 'namkeen'})
        self.assertEqual(data['product_name'], "Haldiram's All In One")
        self.assertEqual(data['category'], 'namkeen')
        self.assertEqual(data['extracted_fields']['food_name']['source'], 'groq')
        self.assertEqual(data['ai']['brand'], "Haldiram's")
        self.assertIn('Name of the food', data['ai']['applied'])

    ADDRESS = 'Sri Venkateshwara Foods, Plot 12, KIADB Industrial Area, Mysuru 570016'

    def test_a_field_is_filled_only_with_evidence_from_the_ocr_text(self):
        # No "Manufactured by" marker, so the normal parser cannot tell this is the address.
        v = vision([line('Haldirams'), line(self.ADDRESS, 10, 60, 600)])
        self.assertFalse(extract_fields(v)['manufacturer_address']['found'])
        good = {'is_food': True, 'food_confidence': 0.9, 'category': 'namkeen',
                'fields': {'manufacturer_address': {'value': self.ADDRESS, 'evidence': self.ADDRESS}}}
        data, _ = self.run_scan(v, good)
        address = data['extracted_fields']['manufacturer_address']
        self.assertTrue(address['found'])
        self.assertEqual((address['value'], address['source']), (self.ADDRESS, 'groq'))
        self.assertLess(address['confidence'], 0.5)                  # shows as "Please check"
        status = {r['rule_id']: r['status'] for r in data['compliance_result']['rules']}
        self.assertEqual(status['R11'], 'PASS')
        self.assertIn('Manufacturer address', data['ai']['applied'])

    def test_invented_values_are_thrown_away(self):
        v = vision([line('Haldirams'), line('Crunchy and tasty', 10, 60)])
        bad = {'is_food': True, 'food_confidence': 0.9, 'category': 'namkeen',
               'fields': {'net_quantity': {'value': '500 g', 'evidence': 'NET WEIGHT 500 g'},
                          'expiry_date': {'value': '12/2027', 'evidence': 'Best before 12/2027'}}}
        data, _ = self.run_scan(v, bad)
        self.assertFalse(data['extracted_fields']['net_quantity']['found'])
        self.assertFalse(data['extracted_fields']['expiry_date']['found'])
        self.assertEqual(data['ai']['applied'], [])

    def test_ocr_values_that_were_read_well_are_never_replaced(self):
        v = vision([line('Net weight 42 g', 10, 10, conf=0.95)])
        data, _ = self.run_scan(v, {'is_food': True, 'food_confidence': 0.9,
                                    'fields': {'net_quantity': {'value': '99 g', 'evidence': 'Net weight 42 g'}}})
        self.assertEqual(data['extracted_fields']['net_quantity']['value'].split()[0], '42')

    def test_if_groq_fails_the_scan_still_works(self):
        v = vision([line('Haldirams')])
        data, _ = self.run_scan(v, groq_error=GroqUnavailable('Could not reach Groq'))
        self.assertEqual(data['status'], 'done')
        self.assertIsNone(data['ai'])
        self.assertEqual(Scan.objects.get().ai_analysis['available'], False)

    def test_a_broken_answer_does_not_break_the_scan(self):
        data, _ = self.run_scan(vision([line('Haldirams')]), ['not', 'a', 'dict'])
        self.assertEqual(data['status'], 'done')

    @override_settings(GROQ_ENABLED=False)
    def test_without_groq_nothing_changes(self):
        data, sent = self.run_scan(vision([line('Haldirams')]), {'is_food': False, 'food_confidence': 1})
        self.assertEqual(sent, [])
        self.assertEqual(data['status'], 'done')
        self.assertIsNone(data['ai'])
        self.assertEqual(data['category'], '')
