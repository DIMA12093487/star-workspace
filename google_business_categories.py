"""Pinned third-party GBP category snapshot, not a complete Maps inventory.

CSV is untrusted data, never code. No runtime download or translation. RU is
an exact region token; API availability does not prove local Maps coverage.
"""
import csv
from functools import lru_cache
import hashlib
import io
from pathlib import Path
import re
from typing import NamedTuple

SOURCE_URL = 'https://raw.githubusercontent.com/jepto/google-business-profile-categories/main/data/categories.csv'
PUBLISHER_URL = 'https://github.com/jepto/google-business-profile-categories'
SOURCE_DATE = '2026-10-31'
SOURCE_SHA256 = '3cb8c884f20efe90c5b20af1733dab516ac0221aec0d4598cec21c3d9d75f585'
PLAN_ID = 'ru-gbp-2026-10-31-sha256-gcid-v1'
DATA_PATH = Path(__file__).parent / 'data' / 'google-business-categories-2026-10-31.csv'


class Category(NamedTuple):
    gcid: str
    label_en: str


@lru_cache(maxsize=1)
def ru_categories():
    """All 4047 RU rows, deterministic hash order (not alphabet/popularity).

    Stable SHA256(GCID) ordering avoids an alphabetic/car-brand prefix taking
    every early slot; it is not a relevance ranking or coverage guarantee.
    Fail closed on a missing/corrupted snapshot rather than generic fallback.
    """
    raw = DATA_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError('Google: повреждён локальный каталог категорий')
    rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
    if len(rows) != 4375 or len({r['gcid'] for r in rows}) != 4375:
        raise ValueError('Google: неверный состав каталога категорий')
    categories = []
    for row in rows:
        label = row['category']
        if (not re.fullmatch(r'gcid:[a-z0-9_]+', row['gcid']) or not label.strip()
                or len(label) > 200 or re.search(r'[\x00-\x1f\x7f]|://|www\.', label, re.I)):
            raise ValueError('Google: некорректная категория')
        if 'RU' in row['regions'].split(';'):
            categories.append(Category(row['gcid'], label))
    if len(categories) != 4047 or len({c.label_en for c in categories}) != 4047:
        raise ValueError('Google: неверный RU-каталог категорий')
    return tuple(sorted(categories, key=lambda c: (hashlib.sha256(c.gcid.encode('utf-8')).digest(), c.gcid)))
