"""Manual-challenge integration; synthetic temporary stores, no network."""
import copy
import unittest
import server
import test_dgis_source_integration as fixtures

class Proof:
    def __init__(self, job_id, fingerprint=None):
        self.job_id=job_id;self.fingerprint=fingerprint;self.used=False;self.calls=[]
    def status(self):return dict(phase='available',busy=False,job_id=self.job_id,checked_at=1,message='TESTONLY')
    def valid_grant(self, job_id, fingerprint):
        self.calls.append(('check',job_id,fingerprint))
        return not self.used and job_id==self.job_id and (self.fingerprint is None or fingerprint==self.fingerprint)
    def consume_grant(self, job_id, fingerprint):
        if not self.valid_grant(job_id,fingerprint):return False
        self.used=True;return True
    def close(self):pass

class ManualIntegration(unittest.TestCase):
    setUp=fixtures.DgisSourceIntegration.setUp
    checkpoint=fixtures.DgisSourceIntegration.checkpoint
    def blocked(self, reason='source_blocked'):
        job=self.store.create(dict(kind='dgis',settings=fixtures.SETTINGS|{'query':'','queries':[]}))
        cp=self.checkpoint(job);cp.update(reason=reason,source_retryable=False)
        saved=self.store.update(job['id'],dict(status='blocked' if reason=='source_blocked' else 'failed',results=[],checkpoint=cp,summary={'reason':reason,'source_retryable':False}))
        return saved,cp
    def manager(self,calls):
        class Reader:
            def run(inner,settings,callback,event,resume=None):
                calls.append((settings,resume))
                return dict(status='cancelled',results=[],progress={},summary={'reason':'cancelled'},errors=[])
            def close(inner):pass
        manager=server.Manager(self.store,dgis_reader_factory=lambda path:Reader(),dgis_profile_busy=lambda path:False)
        self.addCleanup(manager.close);return manager
    def test_explicit_manual_proof_releases_same_blocked_job_only_once(self):
        job,cp=self.blocked();calls=[];manager=self.manager(calls)
        with self.assertRaises(server.Conflict):manager.resume(job['id'])
        proof=Proof(job['id']);manager.dgis_manual=proof
        resumed=manager.resume(job['id']);manager.join()
        self.assertEqual(resumed['id'],job['id']);self.assertEqual(len(self.store.jobs()),1)
        self.assertEqual(calls[0][0],job['settings'])
        submitted=calls[0][1]
        self.assertEqual(submitted,{**cp,'reason':'process_restart','source_retryable':False})
        self.assertTrue(proof.used)
        self.assertEqual(self.store.get(job['id'])['settings'],job['settings'])
        self.store.update(job['id'],dict(status='blocked',checkpoint=cp,summary=job['summary']))
        with self.assertRaises(server.Conflict):manager.resume(job['id'])
    def test_manual_release_still_rejects_corrupt_queue_and_wrong_job(self):
        job,cp=self.blocked();calls=[];manager=self.manager(calls)
        proof=Proof('b'*32);manager.dgis_manual=proof
        with self.assertRaises(server.Conflict):manager.resume(job['id'])
        proof.job_id=job['id']
        for broken in (cp|{'source':'google'},cp|{'settings':{}},cp|{'seeds':['https://evil.invalid/']},cp|{'results':[fixtures.ROW]}):
            self.store.update(job['id'],dict(checkpoint=broken))
            with self.assertRaises(server.Conflict):manager.resume(job['id'])
        self.assertFalse(proof.used);self.assertEqual(calls,[])
    def test_bound_manual_proof_rejects_invalid_original_retryable_without_consuming(self):
        calls=[];manager=self.manager(calls)
        for reason in ('source_blocked','source_unavailable'):
            for value in ('CORRUPT', None, True):
                if reason=='source_unavailable' and value is True:continue
                with self.subTest(reason=reason, value=value):
                    job,cp=self.blocked(reason)
                    if value is None:cp.pop('source_retryable')
                    else:cp['source_retryable']=value
                    job=self.store.update(job['id'],dict(checkpoint=cp))
                    proof=Proof(job['id'],server.dgis_manual_fingerprint(job,cp))
                    manager.dgis_manual=proof
                    before=self.store.get(job['id'])
                    with self.assertRaises(server.Conflict):manager.resume(job['id'])
                    self.assertFalse(proof.used)
                    self.assertEqual(self.store.get(job['id']),before)
                    self.assertEqual(self.store.get_checkpoint(job['id']),cp)
                    self.assertEqual(calls,[])

    def test_manual_proof_binds_full_saved_job_and_private_checkpoint(self):
        job,cp=self.blocked('source_unavailable');calls=[];manager=self.manager(calls)
        fingerprint=server.dgis_manual_fingerprint(job,cp)
        proof=Proof(job['id'],fingerprint);manager.dgis_manual=proof
        altered=copy.deepcopy(cp);altered['seeds']=[]
        self.assertNotEqual(fingerprint,server.dgis_manual_fingerprint(job,altered))
        self.store.update(job['id'],dict(errors=[{'error':'TESTONLY job changed'}]))
        with self.assertRaises(server.Conflict):manager.resume(job['id'])
        self.assertFalse(proof.used)

class ManualHTTP(unittest.TestCase):
    setUp=fixtures.DgisHTTP.setUp
    stop=fixtures.DgisHTTP.stop
    request=fixtures.DgisHTTP.request
    def test_manual_status_passive_and_safe_projection(self):
        self.assertIsNone(getattr(self.manager,'dgis_manual',None))
        code,data,_=self.request('/api/dgis/manual/status')
        self.assertEqual(code,200);self.assertEqual(data['phase'],'idle')
        self.assertFalse(data['busy']);self.assertIsNone(self.manager.dgis_manual)
        self.manager.dgis_manual=Proof('a'*32)
        code,data,_=self.request('/api/dgis/manual/status')
        self.assertEqual(code,200)
        self.assertEqual(set(data),{'phase','busy','job_id','checked_at','message'})
        self.assertNotIn('TESTONLY',data['message'])
    def test_real_service_http_manual_confirm_then_explicit_same_job_resume(self):
        import threading,time
        from dgis_manual import ManualChallengeService
        calls=[]
        class Native:
            def __init__(inner,path):calls.append(('native',str(path)))
            def close(inner):calls.append(('native-close',))
        class Transport:
            def __init__(inner,**kwargs):calls.append(('transport',kwargs))
            def get(inner,url):
                calls.append(('verify',url))
                return dict(status=200,url=url+'?immersive=on',html='<a href="/moscow/rubrics/subrubrics/110539">TESTONLY</a>')
            def close(inner):calls.append(('transport-close',))
        class Reader:
            def run(inner,settings,callback,event,resume=None):
                calls.append(('resume',settings,resume))
                return dict(status='cancelled',results=[],progress={},summary={'reason':'cancelled'},errors=[])
        job=self.store.create(dict(kind='dgis',settings=fixtures.SETTINGS|{'query':'','queries':[]}))
        cp=fixtures.DgisSourceIntegration.checkpoint(self,job);cp.update(reason='source_blocked',source_retryable=False)
        job=self.store.update(job['id'],dict(status='blocked',checkpoint=cp,summary={'reason':'source_blocked'}))
        service=ManualChallengeService(self.store.path,coordination_lock=self.manager.lock,
            search_busy=self.manager.search_busy,profile_busy=lambda path:False,native_factory=Native,transport_factory=Transport)
        self.manager.dgis_manual=service;self.manager.dgis_profile_busy=lambda path:False
        self.manager.dgis_reader_factory=lambda path:Reader()
        before=self.store.jobs()
        self.assertEqual(self.request('/api/dgis/manual/status')[1]['phase'],'idle')
        self.assertEqual(calls,[])
        self.assertEqual(self.request('/api/dgis/manual/start','POST',{'job_id':job['id']})[0],200)
        until=time.monotonic()+2
        while service.status()['phase']!='waiting' and time.monotonic()<until:threading.Event().wait(.002)
        self.assertEqual(service.status()['phase'],'waiting')
        self.assertEqual(self.request('/api/jobs/'+job['id']+'/resume','POST',{})[0],409)
        self.assertEqual([c[0] for c in calls],['native'])
        self.assertEqual(self.request('/api/dgis/manual/confirm','POST',{})[0],200)
        service._thread.join(2)
        state=self.request('/api/dgis/manual/status')[1]
        self.assertEqual(state['phase'],'available');self.assertFalse(state['busy'])
        self.assertEqual([c[0] for c in calls],['native','native-close','transport','verify','transport-close'])
        self.assertFalse(calls[2][1]['headless'])
        self.assertEqual(str(calls[2][1]['profile_dir']),calls[0][1])
        self.assertEqual(self.store.jobs(),before)
        self.assertEqual(self.request('/api/jobs/'+job['id']+'/resume','POST',{})[0],200)
        self.manager.join()
        self.assertEqual(calls[-1][0],'resume');self.assertEqual(calls[-1][1],job['settings'])
        self.assertEqual(calls[-1][2],cp|{'reason':'process_restart','source_retryable':False})
        self.assertEqual(len(self.store.jobs()),1)
        self.assertFalse(service.valid_grant(job['id'],server.dgis_manual_fingerprint(job,cp)))

    def test_start_exact_job_confirm_and_methods_do_not_modify_saved_jobs(self):
        job=self.store.create(dict(kind='dgis',settings=fixtures.SETTINGS|{'query':'','queries':[]}))
        self.store.update(job['id'],dict(status='failed',summary={'reason':'source_unavailable'}))
        calls=[]
        class Service(Proof):
            def start(inner,jid,fp):calls.append(('start',jid,fp));return inner.status()
            def confirm(inner):calls.append(('confirm',));return inner.status()
            def cancel(inner):calls.append(('cancel',));return inner.status()
        self.manager.dgis_manual=Service(job['id']);before=self.store.jobs()
        for action,payload in [('start',{'job_id':job['id']}),('confirm',{}),('cancel',{})]:
            code,data,_=self.request('/api/dgis/manual/'+action,'POST',payload)
            self.assertEqual(code,200,data)
        self.assertEqual(calls[0][0:2],('start',job['id']))
        self.assertRegex(calls[0][2],r'^[a-f0-9]{64}$')
        for action in ('start','confirm','cancel'):
            self.assertEqual(self.request('/api/dgis/manual/'+action)[0],405)
        self.assertEqual(self.request('/api/dgis/manual/status','POST',{})[0],405)
        for body in ({},{'job_id':True},{'job_id':job['id'],'url':'https://evil.invalid/'},{'job_id':'b'*32}):
            self.assertIn(self.request('/api/dgis/manual/start','POST',body)[0],(400,404))
        self.assertEqual(self.request('/api/dgis/manual/confirm','POST',{'confirmed':True})[0],400)
        self.assertEqual(self.store.jobs(),before)
        self.assertEqual([c[0] for c in calls],['start','confirm','cancel'])

if __name__=='__main__':unittest.main()
