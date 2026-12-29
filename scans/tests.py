import io
import json
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import User
from scans.models import Scan


def make_png():
    """A real (tiny) PNG made by Pillow, so the server's image check accepts it."""
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), (200, 30, 30)).save(buffer, 'PNG')
    return buffer.getvalue()


PNG = make_png()
MOCKS = Path(settings.BASE_DIR) / 'mocks'
BLURRY = {'image_quality': {'status': 'too_low', 'reason': 'blurry'}, 'detections': [], 'ocr_lines': []}


def load(name):
    return json.loads((MOCKS / name).read_text(encoding='utf-8'))


def photo(name):
    return SimpleUploadedFile(name, PNG, 'image/png')


class MultiPhotoProductTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='cust', password='secret123', name='Cust', role='customer')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def upload(self, files, field='images'):
        # TestCase keeps everything in one transaction, so run the "after saving" jobs by hand.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post('/api/scans/', {field: files}, format='multipart')

    def scan_of(self, response):
        return self.client.get('/api/scans/%d/' % response.json()['scan_id']).json()

    def test_several_photos_become_one_product_with_a_photo_list(self):
        with mock.patch('pipeline.tasks.get_vision_result', return_value=load('vision_result_sample.json')):
            response = self.upload([photo('front.png'), photo('back.png'), photo('side.png')])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['photo_count'], 3)
        scan = self.scan_of(response)
        self.assertEqual(scan['status'], 'done')
        self.assertEqual(len(scan['images']), 3)
        self.assertEqual(len(set(scan['images'])), 3)
        self.assertEqual(Scan.objects.count(), 1)

    def test_old_single_photo_field_still_works(self):
        with mock.patch('pipeline.tasks.get_vision_result', return_value=load('vision_result_sample.json')):
            response = self.upload([photo('one.png')], field='image')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(self.scan_of(response)['images']), 1)

    def test_more_than_four_photos_is_refused(self):
        response = self.upload([photo('%d.png' % i) for i in range(5)])
        self.assertEqual(response.status_code, 400)
        self.assertIn('at most 4', response.json()['error'])

    def test_no_photo_is_refused(self):
        self.assertEqual(self.client.post('/api/scans/', {}, format='multipart').status_code, 400)

    def test_a_field_missing_in_one_photo_is_taken_from_another(self):
        front = {'image_quality': {'status': 'ok'}, 'detections': [], 'ocr_lines': []}
        with mock.patch('pipeline.tasks.get_vision_result', side_effect=[front, load('vision_result_sample.json')]):
            response = self.upload([photo('front.png'), photo('back.png')])
        scan = self.scan_of(response)
        self.assertEqual(scan['status'], 'done')
        self.assertTrue(scan['extracted_fields']['ingredients']['found'])
        self.assertEqual(scan['extracted_fields']['ingredients']['photo'], 2)

    def test_one_blurry_photo_is_skipped_but_the_product_is_still_checked(self):
        with mock.patch('pipeline.tasks.get_vision_result', side_effect=[BLURRY, load('vision_result_sample.json')]):
            response = self.upload([photo('a.png'), photo('b.png')])
        scan = self.scan_of(response)
        self.assertEqual(scan['status'], 'done')
        self.assertIn('1 of 2 photos', scan['compliance_result']['image_quality_warning'])

    def test_all_photos_blurry_is_low_quality(self):
        with mock.patch('pipeline.tasks.get_vision_result', return_value=BLURRY):
            response = self.upload([photo('a.png'), photo('b.png')])
        self.assertEqual(self.scan_of(response)['status'], 'low_quality')

    def test_the_bigger_printed_name_wins_when_two_photos_have_a_name(self):
        def vision(text, height):
            return {'image_quality': {'status': 'ok'}, 'detections': [], 'ocr_lines': [
                {'text': text, 'box': [10, 10, 300, 10 + height], 'confidence': 0.9, 'language': 'en'},
                {'text': 'small print line one', 'box': [10, 100, 300, 120], 'confidence': 0.9, 'language': 'en'},
                {'text': 'small print line two', 'box': [10, 140, 300, 160], 'confidence': 0.9, 'language': 'en'},
            ]}
        with mock.patch('pipeline.tasks.get_vision_result',
                        side_effect=[vision('Share our passion', 22), vision('Crunchy Oat Cookies', 60)]):
            response = self.upload([photo('back.png'), photo('front.png')])
        self.assertEqual(self.scan_of(response)['product_name'], 'Crunchy Oat Cookies')


class InspectorFlowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username='cust', password='x', name='Cust One', role='customer')
        self.other = User.objects.create_user(username='cust2', password='x', name='Cust Two', role='customer')
        self.inspector = User.objects.create_user(username='insp', password='x', name='Insp One', role='inspector')
        self.insp2 = User.objects.create_user(username='insp2', password='x', name='Insp Two', role='inspector')

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def done_scan(self, owner, name='Test Biscuits'):
        return Scan.objects.create(uploaded_by=owner, image='scans/x.png', status='done', product_name=name,
                                   score=80, verdict='PARTIAL')

    def test_inspector_uploads_one_product_with_several_photos_no_batch(self):
        c = self.client_for(self.inspector)
        with mock.patch('pipeline.tasks.get_vision_result', return_value=load('vision_result_sample.json')):
            with self.captureOnCommitCallbacks(execute=True):
                response = c.post('/api/scans/', {'images': [photo('a.png'), photo('b.png')]}, format='multipart')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['photo_count'], 2)
        self.assertNotIn('batch_id', response.json())
        scan = Scan.objects.get()
        self.assertIsNone(scan.batch)
        self.assertEqual(scan.images.count(), 2)

    def test_green_tick_with_comment_is_visible_to_the_customer(self):
        scan = self.done_scan(self.customer)
        r = self.client_for(self.inspector).post('/api/inspector/scans/%d/review/' % scan.id,
                                                  {'decision': 'verified', 'comment': 'Checked on the pack.'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        seen = self.client_for(self.customer).get('/api/scans/%d/' % scan.id).json()['review']
        self.assertEqual(seen['status'], 'reviewed')
        self.assertEqual(seen['decision'], 'verified')
        self.assertEqual(seen['comment'], 'Checked on the pack.')
        self.assertEqual(seen['reviewed_by_name'], 'Insp One')

    def test_red_dot_needs_a_comment(self):
        scan = self.done_scan(self.customer)
        c = self.client_for(self.inspector)
        r = c.post('/api/inspector/scans/%d/review/' % scan.id, {'decision': 'not_verified', 'comment': ''}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('comment', r.json()['error'])
        r = c.post('/api/inspector/scans/%d/review/' % scan.id,
                   {'decision': 'not_verified', 'comment': 'Expiry date missing.'}, format='json')
        self.assertEqual(r.status_code, 200)
        scan.refresh_from_db()
        self.assertEqual(scan.review_decision, 'not_verified')

    def test_bad_decision_is_refused_and_review_can_be_changed(self):
        scan = self.done_scan(self.customer)
        c = self.client_for(self.inspector)
        self.assertEqual(c.post('/api/inspector/scans/%d/review/' % scan.id, {'decision': 'maybe'}, format='json').status_code, 400)
        c.post('/api/inspector/scans/%d/review/' % scan.id, {'decision': 'not_verified', 'comment': 'Blurry.'}, format='json')
        c.post('/api/inspector/scans/%d/review/' % scan.id, {'decision': 'verified', 'comment': 'Re-checked, fine.'}, format='json')
        scan.refresh_from_db()
        self.assertEqual(scan.review_decision, 'verified')
        self.assertEqual(scan.review_note, 'Re-checked, fine.')

    def test_unfinished_scan_cannot_be_reviewed(self):
        scan = Scan.objects.create(uploaded_by=self.customer, image='scans/x.png', status='processing')
        r = self.client_for(self.inspector).post('/api/inspector/scans/%d/review/' % scan.id,
                                                  {'decision': 'verified'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_customer_cannot_review_and_inspector_cannot_review_other_inspectors_scan(self):
        scan = self.done_scan(self.customer)
        self.assertEqual(self.client_for(self.customer).post('/api/inspector/scans/%d/review/' % scan.id,
                                                             {'decision': 'verified'}, format='json').status_code, 403)
        mine = self.done_scan(self.inspector, 'Own check')
        self.assertEqual(self.client_for(self.insp2).post('/api/inspector/scans/%d/review/' % mine.id,
                                                          {'decision': 'verified'}, format='json').status_code, 404)

    def test_inspector_can_review_their_own_check(self):
        mine = self.done_scan(self.inspector, 'Own check')
        r = self.client_for(self.inspector).post('/api/inspector/scans/%d/review/' % mine.id,
                                                  {'decision': 'verified', 'comment': 'ok'}, format='json')
        self.assertEqual(r.status_code, 200)

    def test_older_confirmation_field_still_counts_as_verified(self):
        scan = self.done_scan(self.customer)
        r = self.client_for(self.inspector).post('/api/inspector/scans/%d/review/' % scan.id,
                                                  {'confirmation': 'Anita, FSO'}, format='json')
        self.assertEqual(r.status_code, 200)
        scan.refresh_from_db()
        self.assertEqual(scan.review_decision, 'verified')

    def test_customer_submissions_list_filters_pending_and_reviewed(self):
        a, b = self.done_scan(self.customer, 'A'), self.done_scan(self.other, 'B')
        self.done_scan(self.inspector, 'Own')
        c = self.client_for(self.inspector)
        c.post('/api/inspector/scans/%d/review/' % a.id, {'decision': 'verified'}, format='json')
        names = lambda q: sorted(s['product_name'] for s in c.get('/api/inspector/customer-scans/' + q).json())
        self.assertEqual(names(''), ['A', 'B'])
        self.assertEqual(names('?review=pending'), ['B'])
        self.assertEqual(names('?review=reviewed'), ['A'])
        self.assertEqual([s['product_name'] for s in c.get('/api/inspector/scans/?scope=mine').json()], ['Own'])

    def test_customer_comment(self):
        scan = self.done_scan(self.customer)
        c = self.client_for(self.customer)
        r = c.post('/api/scans/%d/comment/' % scan.id, {'comment': 'Tastes salty.'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['customer_comment'], 'Tastes salty.')
        self.assertEqual(self.client_for(self.inspector).get('/api/scans/%d/' % scan.id).json()['customer_comment'], 'Tastes salty.')
        self.assertEqual(c.post('/api/scans/%d/comment/' % scan.id, {'comment': 'x' * 1001}, format='json').status_code, 400)
        self.assertEqual(self.client_for(self.other).post('/api/scans/%d/comment/' % scan.id, {'comment': 'hi'}, format='json').status_code, 404)
        self.assertEqual(self.client_for(self.inspector).post('/api/scans/%d/comment/' % scan.id, {'comment': 'hi'}, format='json').status_code, 403)

    def test_owner_can_correct_the_product_name(self):
        scan = self.done_scan(self.customer, 'One')
        r = self.client_for(self.customer).post('/api/scans/%d/name/' % scan.id, {'product_name': "  Haldiram's   All In One "}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['product_name'], "Haldiram's All In One")
        self.assertEqual(self.client_for(self.customer).post('/api/scans/%d/name/' % scan.id, {'product_name': 'x'}, format='json').status_code, 400)
        self.assertEqual(self.client_for(self.other).post('/api/scans/%d/name/' % scan.id, {'product_name': 'Hacked'}, format='json').status_code, 404)

    def test_barcode_is_saved_from_the_photos(self):
        sample = load('vision_result_sample.json')
        sample = dict(sample, ocr_lines=sample['ocr_lines'] + [
            {'text': '8 901030 824746', 'box': [5, 5, 90, 20], 'confidence': 0.9, 'language': 'en'}])
        with mock.patch('pipeline.tasks.get_vision_result', return_value=sample):
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client_for(self.customer).post('/api/scans/', {'images': [photo('a.png')]}, format='multipart')
        self.assertEqual(Scan.objects.get(id=r.json()['scan_id']).barcode, '8901030824746')
        self.assertEqual(self.client_for(self.customer).get('/api/scans/%d/' % r.json()['scan_id']).json()['barcode'], '8901030824746')


class DeleteHistoryTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username='cust', password='x', name='Cust One', role='customer')
        self.other = User.objects.create_user(username='cust2', password='x', name='Cust Two', role='customer')
        self.insp = User.objects.create_user(username='insp', password='x', name='Insp One', role='inspector')
        self.insp2 = User.objects.create_user(username='insp2', password='x', name='Insp Two', role='inspector')
        self.admin = User.objects.create_user(username='adm', password='x', name='Admin', role='admin')

    def c(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def make(self, owner, name='Biscuits', **extra):
        return Scan.objects.create(uploaded_by=owner, image='scans/%s.png' % name, status=extra.pop('status', 'done'),
                                   product_name=name, score=80, verdict='PARTIAL', **extra)

    def review(self, scan, inspector=None):
        self.c(inspector or self.insp).post('/api/inspector/scans/%d/review/' % scan.id,
                                            {'decision': 'verified', 'comment': 'ok'}, format='json')

    def test_customer_really_deletes_an_unreviewed_product_and_its_photo_files(self):
        with mock.patch('pipeline.tasks.get_vision_result', return_value=load('vision_result_sample.json')):
            with self.captureOnCommitCallbacks(execute=True):
                r = self.c(self.customer).post('/api/scans/', {'images': [photo('a.png'), photo('b.png')]}, format='multipart')
        scan = Scan.objects.get(id=r.json()['scan_id'])
        files = [p.image.path for p in scan.images.all()]
        self.assertTrue(all(Path(f).exists() for f in files))
        result = self.c(self.customer).delete('/api/scans/%d/' % scan.id)
        self.assertEqual((result.status_code, result.json()), (200, {'result': 'deleted'}))
        self.assertFalse(Scan.objects.filter(id=scan.id).exists())
        self.assertFalse(any(Path(f).exists() for f in files))
        self.assertEqual(self.c(self.customer).get('/api/scans/').json(), [])

    def test_a_reviewed_product_is_only_hidden_and_stays_in_the_inspectors_records(self):
        scan = self.make(self.customer)
        self.review(scan)
        result = self.c(self.customer).delete('/api/scans/%d/' % scan.id)
        self.assertEqual(result.json(), {'result': 'hidden'})
        self.assertTrue(Scan.objects.filter(id=scan.id).exists())
        self.assertEqual(self.c(self.customer).get('/api/scans/').json(), [])
        self.assertEqual(self.c(self.customer).get('/api/scans/%d/' % scan.id).status_code, 404)
        self.assertEqual([s['scan_id'] for s in self.c(self.insp).get('/api/inspector/customer-scans/').json()], [scan.id])
        self.assertEqual(self.c(self.insp).get('/api/inspector/summary/').json()['reviewed'], 1)   # the daily report keeps it

    def test_other_people_cannot_delete_it(self):
        scan = self.make(self.customer)
        self.assertEqual(self.c(self.other).delete('/api/scans/%d/' % scan.id).status_code, 404)
        self.assertEqual(self.c(self.admin).delete('/api/scans/%d/' % scan.id).status_code, 403)
        self.assertEqual(APIClient().delete('/api/scans/%d/' % scan.id).status_code, 401)
        self.assertTrue(Scan.objects.filter(id=scan.id).exists())

    def test_a_product_still_being_checked_cannot_be_deleted(self):
        scan = self.make(self.customer, status='processing')
        self.assertEqual(self.c(self.customer).delete('/api/scans/%d/' % scan.id).status_code, 400)

    def test_inspector_removing_a_customer_submission_only_hides_it_for_that_inspector(self):
        scan = self.make(self.customer)
        self.review(scan)
        r = self.c(self.insp).delete('/api/scans/%d/' % scan.id)
        self.assertEqual(r.json(), {'result': 'hidden'})
        self.assertEqual(self.c(self.insp).get('/api/inspector/customer-scans/').json(), [])
        self.assertEqual(len(self.c(self.insp2).get('/api/inspector/customer-scans/').json()), 1)   # a colleague still sees it
        self.assertEqual(len(self.c(self.customer).get('/api/scans/').json()), 1)                   # and so does the customer
        self.assertEqual(self.c(self.insp).get('/api/inspector/summary/').json()['reviewed'], 1)

    def test_inspector_own_checks_unreviewed_deleted_reviewed_hidden(self):
        fresh, done = self.make(self.insp, 'Fresh'), self.make(self.insp, 'Done')
        self.review(done)
        self.assertEqual(self.c(self.insp).delete('/api/scans/%d/' % fresh.id).json(), {'result': 'deleted'})
        self.assertEqual(self.c(self.insp).delete('/api/scans/%d/' % done.id).json(), {'result': 'hidden'})
        self.assertEqual(self.c(self.insp).get('/api/inspector/scans/?scope=mine').json(), [])

    def test_clear_history_for_a_customer_skips_products_still_being_checked(self):
        a, b, busy = self.make(self.customer, 'A'), self.make(self.customer, 'B'), self.make(self.customer, 'C', status='processing')
        self.review(b)
        self.make(self.other, 'Not mine')
        r = self.c(self.customer).post('/api/scans/clear/', {'scope': 'history'}, format='json')
        self.assertEqual(r.json(), {'deleted': 1, 'hidden': 1})
        self.assertEqual([s['scan_id'] for s in self.c(self.customer).get('/api/scans/').json()], [busy.id])
        self.assertEqual(Scan.objects.filter(product_name='Not mine').count(), 1)

    def test_clear_for_an_inspector_never_hides_waiting_customer_products(self):
        waiting, done = self.make(self.customer, 'Waiting'), self.make(self.customer, 'Done')
        self.review(done)
        mine = self.make(self.insp, 'Mine')
        c = self.c(self.insp)
        self.assertEqual(c.post('/api/scans/clear/', {'scope': 'submissions'}, format='json').json(), {'deleted': 0, 'hidden': 1})
        self.assertEqual([s['scan_id'] for s in c.get('/api/inspector/customer-scans/').json()], [waiting.id])
        self.assertEqual(c.post('/api/scans/clear/', {'scope': 'mine'}, format='json').json(), {'deleted': 1, 'hidden': 0})
        self.assertFalse(Scan.objects.filter(id=mine.id).exists())

    def test_clear_refuses_wrong_scopes(self):
        self.assertEqual(self.c(self.customer).post('/api/scans/clear/', {'scope': 'mine'}, format='json').status_code, 400)
        self.assertEqual(self.c(self.customer).post('/api/scans/clear/', {'scope': 'submissions'}, format='json').status_code, 400)
        self.assertEqual(self.c(self.insp).post('/api/scans/clear/', {'scope': 'history'}, format='json').status_code, 400)
        self.assertEqual(self.c(self.customer).post('/api/scans/clear/', {}, format='json').status_code, 400)

    def test_a_not_food_scan_can_be_deleted_by_its_owner(self):
        scan = self.make(self.customer, status='not_food')
        self.assertEqual(self.c(self.customer).delete('/api/scans/%d/' % scan.id).json(), {'result': 'deleted'})

    def test_hidden_products_still_feed_the_verified_alternatives(self):
        scan = self.make(self.customer, 'Mango Pickle')
        self.review(scan)
        self.c(self.customer).delete('/api/scans/%d/' % scan.id)
        self.assertEqual(Scan.objects.filter(review_decision='verified').count(), 1)


class BrowserCacheTests(TestCase):
    def test_pages_must_be_re_checked_by_the_browser(self):
        response = self.client.get('/app/signin/')
        self.assertEqual(response['Cache-Control'], 'no-cache')
        self.assertNotIn('Cache-Control', self.client.get('/api/auth/me/'))

    def test_every_script_and_style_link_carries_a_version_so_old_copies_are_never_reused(self):
        html = self.client.get('/app/result/').content.decode('utf-8')
        for name in ('config.js', 'api.js', 'layout.js', 'result.js', 'style.css'):
            self.assertRegex(html, r'/static/(js|css)/%s\?v=\d+"' % name.replace('.', r'\.'))
        self.assertIn('fonts.googleapis.com', html)          # other links are left alone
        self.assertNotRegex(html, r'fonts\.googleapis\.com[^"]*\?v=')

    def test_the_version_changes_when_the_file_changes(self):
        import os, re
        from django.contrib.staticfiles import finders
        path = finders.find('js/config.js')
        before = re.search(r'config\.js\?v=(\d+)', self.client.get('/app/signin/').content.decode()).group(1)
        old = os.stat(path).st_mtime
        try:
            os.utime(path, (old + 100, old + 100))
            after = re.search(r'config\.js\?v=(\d+)', self.client.get('/app/signin/').content.decode()).group(1)
        finally:
            os.utime(path, (old, old))
        self.assertNotEqual(before, after)

    def test_unknown_page_is_404(self):
        self.assertEqual(self.client.get('/app/does_not_exist/').status_code, 404)
