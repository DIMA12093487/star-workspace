"""Explicit address geography only; no inferred satellite-city membership."""
import re


def _part(value):
    return re.sub(r'\s+', ' ', value.casefold().replace('ё','е').strip().rstrip('.')).strip()


def is_in_scope(address, city, include_moscow_region=False):
    if not isinstance(address,str) or not isinstance(city,str): return False
    parts=[_part(v) for v in address.split(',')]
    city=_part(city)
    if city not in ('москва','moscow'): return city in parts
    if any(re.fullmatch(r'(?:г\.?\s+|город\s+)?москва|moscow',v) for v in parts): return True
    return include_moscow_region is True and any(re.fullmatch(r'московская\s+(?:область|обл)|подмосковье|moscow\s+(?:oblast|region)',v) for v in parts)
