"""A simple nutrition grade, A (best) to E, worked out from the nutrition values per 100 g.

It follows the points table of the 2017 Nutri-Score for general foods. It is an approximation
for a student project: the fibre value is not read from Indian labels (it counts as 0), and the
share of fruit and vegetables is unknown. Used only to compare products with each other.
"""

ENERGY_KJ = [335, 670, 1005, 1340, 1675, 2010, 2345, 2680, 3015, 3350]
SUGARS = [4.5, 9, 13.5, 18, 22.5, 27, 31, 36, 40, 45]
SATURATED_FAT = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
SODIUM_MG = [90, 180, 270, 360, 450, 540, 630, 720, 810, 900]
FIBRE = [0.9, 1.9, 2.8, 3.7, 4.7]
PROTEIN = [1.6, 3.2, 4.8, 6.4, 8.0]

GRADE_ORDER = 'ABCDE'


def points(value, steps):
    """One point for every limit that the value is above."""
    return sum(1 for limit in steps if value > limit)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def grade_from_values(energy_kcal, sugars_g, saturated_fat_g, sodium_mg, protein_g=None, fibre_g=None):
    """Returns {"grade", "points", "complete"}, or None when there is too little to judge.
    Needs the energy and at least one of sugars, saturated fat and sodium."""
    energy = number(energy_kcal)
    sugars, sat, sodium = number(sugars_g), number(saturated_fat_g), number(sodium_mg)
    if energy is None or (sugars is None and sat is None and sodium is None):
        return None
    protein, fibre = number(protein_g), number(fibre_g)

    bad = (points(energy * 4.184, ENERGY_KJ) + points(sugars or 0, SUGARS)
           + points(sat or 0, SATURATED_FAT) + points(sodium or 0, SODIUM_MG))
    fibre_points = points(fibre or 0, FIBRE)
    protein_points = points(protein or 0, PROTEIN)
    # Rule of the table: a very "bad" food does not get credit for its protein.
    good = fibre_points if bad >= 11 else fibre_points + protein_points
    total = bad - good

    if total <= -1:
        grade = 'A'
    elif total <= 2:
        grade = 'B'
    elif total <= 10:
        grade = 'C'
    elif total <= 18:
        grade = 'D'
    else:
        grade = 'E'
    return {'grade': grade, 'points': total,
            'complete': None not in (sugars, sat, sodium)}


def grade_for_fields(extracted_fields):
    """Grade for a scan's EXTRACTED FIELDS (or None)."""
    nutrition = ((extracted_fields or {}).get('nutrition') or {})
    values = nutrition.get('value') if nutrition.get('found') else None
    if not isinstance(values, dict):
        return None
    return grade_from_values(values.get('energy_kcal'), values.get('total_sugars_g'),
                             values.get('saturated_fat_g'), values.get('sodium_mg'),
                             values.get('protein_g'), values.get('fibre_g'))


def is_better(grade_a, grade_b):
    """True when grade_a is a better (earlier) letter than grade_b."""
    return GRADE_ORDER.index(grade_a) < GRADE_ORDER.index(grade_b)
