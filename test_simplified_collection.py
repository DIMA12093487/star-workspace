"""TESTONLY simplified collection does not probe messenger accounts."""
import copy,sys,tempfile,threading,types,unittest
from pathlib import Path
from unittest.mock import patch
import server

class NoAutomaticRegistration(unittest.TestCase):
    def run_case(self,cancel_in_reader=False):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-clean-collection-') as tmp:
            store=server.Store(Path(tmp));calls=[];event=threading.Event()
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва','ranges_mode':True,'until_target':True,'finish_target':True}})
            result={'status':'completed','results':[{'key':'org:123','name':'TESTONLY','phones':['+12025550101'],'emails':['test@example.com'],'preparation_status':'ready'}], 'progress':{'stage':'finished','elapsed_seconds':2,'reviewed':40,'accepted':1},'summary':{'reason':'limit_reached','collection':{'enabled':True,'shortlisted':1,'prepared':1}},'errors':[]}
            class Reader:
                def run(self,*args,**kwargs):
                    calls.append('reader')
                    if cancel_in_reader:event.set()
                    return copy.deepcopy(result)
            def probe(*args,**kwargs):calls.append('phone_registration');return args[2]
            manager=server.Manager(store,reader_factory=lambda _:Reader())
            try:
                with patch.dict(sys.modules,{'lead_registration':types.SimpleNamespace(enrich_registration=probe)}):manager._run(job,event)
                return store.get(job['id']),calls
            finally:manager.close();store.close()
    def test_finished_collection_keeps_public_contacts_without_account_probes(self):
        saved,calls=self.run_case()
        self.assertEqual(calls,['reader'])
        self.assertEqual(saved['status'],'completed')
        self.assertEqual(saved['results'][0]['phones'],['+12025550101'])
        self.assertEqual(saved['results'][0]['emails'],['test@example.com'])
        self.assertNotIn('registration_checks',saved['results'][0])
        self.assertEqual(saved['progress']['stage'],'finished')
        self.assertEqual(saved['summary']['dedup']['mode'],'local')
    def test_cancel_retains_rows_without_starting_phone_probes(self):
        saved,calls=self.run_case(True)
        self.assertEqual(calls,['reader'])
        self.assertEqual(saved['status'],'cancelled');self.assertEqual(saved['summary']['reason'],'cancelled')
        self.assertEqual(len(saved['results']),1)
if __name__=='__main__':unittest.main()
