"""TESTONLY no suffix-copy JSON parsing, exact legacy object sequence."""
import json,unittest,importlib.util
from pathlib import Path
from unittest.mock import patch
import maps_reader as m
class OffsetDecoder(unittest.TestCase):
 def test_decoder_receives_original_buffer_and_nonzero_offset(self):
  text='TESTONLY prefix {"type":"business","id":"101"} trailing'
  real=json.JSONDecoder();observed=[]
  class Spy:
   def raw_decode(self,buffer,idx=0):
    observed.append(idx)
    selftest.assertIs(buffer,text,'do not copy full remaining HTML for each candidate')
    return real.raw_decode(buffer,idx)
  selftest=self
  with patch.object(m.p.json,'JSONDecoder',return_value=Spy()):
   self.assertEqual(list(m.p.objects(text)),[{'type':'business','id':'101'}])
  self.assertEqual(observed,[text.index('{')])
 def test_recorded_page_emits_same_objects_as_original_parser(self):
  spec=importlib.util.spec_from_file_location('TESTONLY_original_parser',str(Path(__file__).resolve().parent/'vendor'/'lead_search_pipeline.py'));assert spec is not None and spec.loader is not None;old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
  f=Path('.runtime/evidence/7aa32471bada44cbbfd19291582c6c1d/4f78d1e3205a7a81c34e.html')
  if not f.exists():self.skipTest('captured source not present')
  text=f.read_text(encoding='utf-8');self.assertEqual(list(m.p.objects(text)),list(old.objects(text)))
if __name__=='__main__':unittest.main()
