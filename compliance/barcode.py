"""Reads the product's barcode NUMBER (EAN-13) from the printed digits under the bars."""
import re

DIGITS_ONLY_LINE = re.compile(r'[A-Za-z]{2,}')
THIRTEEN_DIGITS = re.compile(r'(?<!\d)(\d(?:[ \-]?\d){12})(?!\d)')


def ean13_ok(digits):
    """The last digit of an EAN-13 is a check digit; a misread number almost never passes."""
    if len(digits) != 13 or not digits.isdigit():
        return False
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(digits[:12]))
    return (10 - total % 10) % 10 == int(digits[12])


def find_barcode(vision_results):
    """vision_results = the VISION RESULT of each photo. Returns a 13-digit string or ''.
    Numbers that start with 890 (India) win over other valid numbers."""
    found = []
    for result in vision_results:
        for line in result.get('ocr_lines', []):
            text = str(line.get('text', ''))
            if DIGITS_ONLY_LINE.search(text):      # the number under the bars has no words
                continue
            for match in THIRTEEN_DIGITS.finditer(text):
                digits = re.sub(r'\D', '', match.group(1))
                if ean13_ok(digits):
                    found.append(digits)
    for digits in found:
        if digits.startswith('890'):
            return digits
    return found[0] if found else ''
