from django.test import SimpleTestCase

from compliance.barcode import ean13_ok, find_barcode
from compliance.engine import detections_with_logo_text
from compliance.extraction import extract_fields
from compliance.health import grade_for_fields, grade_from_values


def line(text, x, y, w=120, h=20, conf=0.9):
    return {'text': text, 'box': [x, y, x + w, y + h], 'confidence': conf, 'language': 'en'}


def vision(lines, detections=()):
    return {'image_quality': {'status': 'ok'}, 'detections': list(detections), 'ocr_lines': lines}


class AddressSplitAcrossBoxes(SimpleTestCase):
    def test_manufactured_and_by_in_two_boxes_on_one_row(self):
        # This is how EasyOCR really read the Haldiram's photo.
        v = vision([
            line('Manufactured', 136, 152, 130), line('By:', 278, 150, 40),
            line('C-3, Sector-67, Noida-201307 , Gautam', 136, 174, 330),
            line('Budh Nagar; (UP), India', 136, 198, 250),
        ])
        address = extract_fields(v)['manufacturer_address']
        self.assertTrue(address['found'])
        self.assertIn('Sector-67', address['value'])
        self.assertTrue(address['value'].startswith('C-3'))

    def test_a_single_box_still_works(self):
        v = vision([line('Mktd. by: Hindustan Unilever Ltd, Mumbai 400099', 10, 10, 400)])
        self.assertTrue(extract_fields(v)['manufacturer_address']['found'])

    def test_no_marker_no_address(self):
        v = vision([line('Crunchy snack', 10, 10), line('Best enjoyed fresh', 10, 40)])
        self.assertFalse(extract_fields(v)['manufacturer_address']['found'])


class FssaiLogoFromText(SimpleTestCase):
    def logo(self, text, conf=0.8):
        found = detections_with_logo_text(vision([line(text, 10, 10)]) | {})
        return any(d['class'] == 'fssai_logo' for d in found)

    def test_lowercase_logo_word_next_to_licence(self):
        v = vision([line('fssai Lic No: 10014011001919', 10, 10, 300, conf=0.83)])
        self.assertTrue(any(d['class'] == 'fssai_logo' for d in detections_with_logo_text(v)))

    def test_standalone_word_any_case(self):
        v = vision([line('FSSAI', 10, 10)])
        self.assertTrue(any(d['class'] == 'fssai_logo' for d in detections_with_logo_text(v)))

    def test_plain_printed_text_in_capitals_is_not_a_logo(self):
        v = vision([line('FSSAI Lic. No. 10012022000277', 10, 10, 300)])
        self.assertFalse(any(d['class'] == 'fssai_logo' for d in detections_with_logo_text(v)))

    def test_a_real_detection_is_kept_and_not_duplicated(self):
        v = vision([line('fssai', 10, 10)], detections=[{'class': 'fssai_logo', 'confidence': 0.9, 'box': [0, 0, 5, 5]}])
        self.assertEqual(sum(1 for d in detections_with_logo_text(v) if d['class'] == 'fssai_logo'), 1)


class BarcodeReading(SimpleTestCase):
    def test_checksum(self):
        self.assertTrue(ean13_ok('8901030824746'))
        self.assertFalse(ean13_ok('8901030824747'))
        self.assertFalse(ean13_ok('12345'))

    def test_spaced_number_under_the_bars(self):
        self.assertEqual(find_barcode([vision([line('8 901030 824746', 10, 10)])]), '8901030824746')

    def test_a_14_digit_fssai_number_is_not_a_barcode(self):
        self.assertEqual(find_barcode([vision([line('10012022000217', 10, 10)])]), '')

    def test_lines_with_words_are_ignored(self):
        self.assertEqual(find_barcode([vision([line('Batch 8901030824746 MRP', 10, 10)])]), '')

    def test_indian_number_wins_and_other_photos_are_searched(self):
        photos = [vision([line('4006381333931', 10, 10)]), vision([line('8901030824746', 10, 10)])]
        self.assertEqual(find_barcode(photos), '8901030824746')

    def test_none_found(self):
        self.assertEqual(find_barcode([vision([line('hello', 1, 1)])]), '')


class NutritionGrade(SimpleTestCase):
    def test_salty_sugary_soup_is_e(self):
        self.assertEqual(grade_from_values(332, 21.7, 1.4, 4933, 8.5)['grade'], 'E')

    def test_plain_oats_is_a(self):
        self.assertEqual(grade_from_values(370, 1, 1.2, 10, 13, 10)['grade'], 'A')

    def test_too_little_data(self):
        self.assertIsNone(grade_from_values(300, None, None, None))
        self.assertIsNone(grade_from_values(None, 5, 1, 100))

    def test_missing_values_are_flagged_incomplete(self):
        result = grade_from_values(200, 5, None, None)
        self.assertFalse(result['complete'])

    def test_from_extracted_fields(self):
        fields = {'nutrition': {'found': True, 'value': {'energy_kcal': 558, 'total_sugars_g': 2.25,
                                                         'saturated_fat_g': 15.33, 'sodium_mg': 587,
                                                         'protein_g': 15.36}}}
        self.assertEqual(grade_for_fields(fields)['grade'], 'E')
        self.assertIsNone(grade_for_fields({'nutrition': {'found': False}}))
        self.assertIsNone(grade_for_fields(None))
