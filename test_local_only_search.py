"""TESTONLY user-approved local-first parser must not call Google to search."""
import json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import server
import maps_reader as m
from test_maps_reader import row
class LocalOnlySearch(unittest.TestCase):
 def test_production_manager_search_survives_revoked_google_and_excludes_local(self):
  with tempfile.TemporaryDirectory() as tmp:
   s=server.Store(Path(tmp));manager=server.Manager(s)
   try:
    old=s.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
    s.update(old['id'],{'status':'completed','results':[{'key':'org:101','name':'TESTONLY Old','chain_id':'777'}]})
    current=s.create({'kind':'maps','settings':{'query':'автосервис','city':'Москва','limit':1}})
    rows=[row('102',chain={'id':'777'})|{'title':'TESTONLY Old different branch'},row('103')|{'title':'TESTONLY New'}]
    with patch.object(m.p,'read_sheets',side_effect=AssertionError('Google forbidden for local-only search')) as google,patch.object(m.SafeHTTP,'get',return_value=json.dumps(rows,ensure_ascii=False)):
     manager._run(current,threading.Event())
    result=s.get(current['id']);self.assertEqual([r['key'] for r in result['results']],['org:103']);google.assert_not_called()
    self.assertEqual(result['summary']['dedup'],{'mode':'local','google_checked':False})
    self.assertEqual(result['summary']['rejection_counts'].get('already_known'),1)
   finally:manager.close();s.close()
if __name__=='__main__':unittest.main()
