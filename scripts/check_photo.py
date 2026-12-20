"""Runs the AI + the compliance rules on ONE photo, without Django and without uploading.

    python scripts/check_photo.py path/to/photo.png
    python scripts/check_photo.py --json ml_data/vision_out/knorr1_back.json
        (the second form skips the AI and reuses a saved result: very fast)

Saves:  ml_data/vision_out/<photo name>.json      the AI result
        ml_data/vision_out/<photo name>_ocr.txt   every OCR line, top to bottom
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from compliance.default_rules import DEFAULT_RULES  # noqa: E402
from compliance.extraction import extract_fields  # noqa: E402
from compliance.rule_logic import evaluate_rules  # noqa: E402

LOW_CONF = 0.5
GRAM_KEYS = ['protein_g', 'carbohydrate_g', 'total_sugars_g', 'total_fat_g', 'saturated_fat_g']


def safe(text):
    return str(text).encode('ascii', 'replace').decode('ascii')


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    out_dir = ROOT / 'ml_data' / 'vision_out'
    out_dir.mkdir(parents=True, exist_ok=True)

    if args[0] == '--json':
        path = Path(args[1])
        vision = json.load(open(path, encoding='utf-8'))
        name = path.stem
    else:
        path = Path(args[0])
        name = path.stem
        from ai_vision import analyze_image
        print('Reading the photo with YOLO + EasyOCR (the first run is slow)...')
        vision = analyze_image(str(path))
        (out_dir / (name + '.json')).write_text(
            json.dumps(vision, indent=2, ensure_ascii=False), encoding='utf-8')

    quality = vision.get('image_quality', {})
    print('IMAGE QUALITY:', quality.get('status'), safe(quality.get('reason', '')))
    if quality.get('status') == 'too_low':
        print('The photo was rejected as too low quality, so nothing else was read.')
        return

    lines = sorted(vision.get('ocr_lines', []), key=lambda l: (l['box'][1], l['box'][0]))
    ocr_path = out_dir / (name + '_ocr.txt')
    ocr_path.write_text('\n'.join('%.2f | y=%-5d | %s' % (l['confidence'], l['box'][1], l['text'])
                                  for l in lines), encoding='utf-8')

    print('\nYOLO DETECTIONS')
    for d in vision.get('detections', []):
        print('   %-16s %.2f  %s' % (d['class'], d['confidence'], d['box']))
    print('\nOCR: %d lines read, average confidence %.2f  (saved to %s)' % (
        len(lines), sum(l['confidence'] for l in lines) / max(len(lines), 1), ocr_path))

    fields = extract_fields(vision)
    print('\nFIELDS')
    for key, f in fields.items():
        flag = ''
        if f['found'] and f['confidence'] < LOW_CONF:
            flag = '  <-- LOW CONFIDENCE'
        value = safe(f['value'])
        print('   %-22s found=%-5s conf=%.2f  %s%s' % (key, f['found'], f['confidence'], value[:90], flag))
    nutrition = fields['nutrition']['value'] if fields['nutrition']['found'] else {}
    too_big = [k for k in GRAM_KEYS if isinstance(nutrition.get(k), (int, float)) and nutrition[k] > 100]
    if too_big:
        print('   WARNING: impossible nutrition values (more than 100 g in 100 g): %s'
              ' -> the decimal point was probably not read by OCR' % ', '.join(too_big))

    rules, score, verdict = evaluate_rules([dict(r) for r in DEFAULT_RULES], fields,
                                           vision.get('detections', []), partial_min=70)
    print('\nRULES')
    for r in rules:
        print('   %s %-4s %-34s %s' % (r['rule_id'], r['status'], r['name'], r['reason']))
    print('\nSCORE %s   VERDICT %s' % (score, verdict))


main()