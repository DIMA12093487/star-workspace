"""Equivalent SSR object iterator without quadratic suffix allocations."""
import json,re
PREFIX=re.compile(r'\{(?=\s*"(?:type|id|name|title|geoid|kind|businessId)")')
def objects(text):
 decoder=json.JSONDecoder()
 for match in PREFIX.finditer(text):
  try:
   item,_=decoder.raw_decode(text,match.start())
   if isinstance(item,dict):yield item
  except (ValueError,RecursionError):continue
