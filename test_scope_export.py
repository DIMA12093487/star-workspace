"""TESTONLY export scope continuity; no network, accounts or database."""
import json,unittest
from exports import export_job
class ScopeExport(unittest.TestCase):
    def test_explicit_moscow_region_scope_is_preserved_in_json(self):
        for enabled in (True,False):
            raw,_,_=export_job({'id':'a'*32,'settings':{'city':'Москва','include_moscow_region':enabled},'results':[]},'json')
            self.assertIs(json.loads(raw)['settings'].get('include_moscow_region'),enabled)
if __name__=='__main__':unittest.main()
