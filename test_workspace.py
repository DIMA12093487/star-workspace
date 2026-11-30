"""TESTONLY temporary workspaces: qualification is local and never sends."""
import unittest
import test_server


class WorkspaceTests(unittest.TestCase):
    setUp=test_server.HTTPTests.setUp
    stop=test_server.HTTPTests.stop
    request=test_server.HTTPTests.request
    def seed(self):
        _, job, _ = self.request('/api/jobs', 'POST', {'kind':'maps','settings':{'query':'цветы','city':'Москва','limit':1}})
        self.manager.join()
        key = self.store.get(job['id'])['results'][0]['key']
        self.request('/api/import', 'POST', {'job_id':job['id'],'keys':[key]})
        return key

    def test_local_draft_is_not_send_and_recipient_must_be_in_saved_sources(self):
        _,job,_=self.request('/api/jobs','POST',{'kind':'maps','settings':{'query':'цветы','city':'Москва','limit':1}})
        self.manager.join()
        record=self.store.get(job['id'])['results'][0]|{'telegram':['https://t.me/testonly_business']}
        self.store.update(job['id'],{'results':[record]})
        self.request('/api/import','POST',{'job_id':job['id'],'keys':[record['key']]})
        body={'key':record['key'],'revision':0,'channel':'telegram','recipient':'https://t.me/testonly_business','text':'TESTONLY черновик, не отправлять'}
        status,lead,_=self.request('/api/workspace/draft','POST',body)
        self.assertEqual(status,200)
        self.assertEqual(lead['draft']['state'],'local_only')
        self.assertFalse(lead['draft']['sent'])
        self.assertEqual(lead['history'][0]['type'],'draft_saved')
        self.assertEqual(self.request('/api/leads')[1][0],lead)
        import sqlite3
        from pathlib import Path
        import server
        path=Path(self.tmp.name)/'draft-reopen-TESTONLY';path.mkdir()
        with sqlite3.connect(path/'workspace.sqlite3') as target: self.store.db.backup(target)
        target.close()
        reopened=server.Store(path)
        try: self.assertEqual(reopened.leads()[0]['draft'],lead['draft'])
        finally: reopened.close()
        for patch in ({'recipient':'https://t.me/random_person'},{'channel':'whatsapp'},{'text':'x'*4001},{'send':True}):
            self.assertEqual(self.request('/api/workspace/draft','POST',body|{'revision':1}|patch)[0],400)
        self.assertEqual(self.request('/api/messages/send','POST',body|{'approved':True})[0],404)
        self.assertEqual(self.request('/api/leads')[1][0],lead)

    def test_qualification_history_survives_disk_reopen(self):
        import server
        from pathlib import Path
        key=self.seed()
        lead=self.store.leads()[0]
        path=Path(self.tmp.name)/'restart-TESTONLY'
        first=server.Store(path)
        try:
            job=first.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
            first.update(job['id'],{'results':[lead],'status':'completed'})
            first.import_leads({'job_id':job['id'],'keys':[key]})
            saved=first.qualify({'key':key,'revision':0,'stage':'hold','priority':'low','contact_role':'','next_action':'TESTONLY позже','note':'TESTONLY persisted'})
        finally: first.close()
        second=server.Store(path)
        try: self.assertEqual(second.leads()[0],saved)
        finally: second.close()

    def test_connection_snapshot_passive_and_probe_explicit(self):
        import communications
        from unittest.mock import patch
        with patch.object(communications,'check_connections',return_value=communications.connection_status()) as probe:
            self.assertEqual(self.request('/api/connections')[0],200)
            probe.assert_not_called()
            self.assertEqual(self.request('/api/connections/check','POST',{'provider':'telegram'})[0],200)
            probe.assert_called_once_with(provider='telegram',timeout_seconds=40)
            self.assertEqual(self.request('/api/connections/check','POST',{'provider':'telegram','send':True})[0],400)
            self.assertEqual(self.request('/api/connections/check','POST',{'provider':'personal'})[0],400)
            self.assertEqual(self.request('/api/connections/check','POST',{'provider':'telegram'},headers={'Origin':''})[0],403)
            self.assertEqual(self.request('/api/messages/send','POST',{})[0],404)

    def test_qualification_update_roundtrip_history_and_strict_fields(self):
        key = self.seed()
        body = {'key':key,'revision':0,'stage':'qualified','priority':'high','contact_role':'неизвестен','next_action':'Проверить официальный контакт','note':'TESTONLY заметка'}
        status, saved, _ = self.request('/api/workspace/update', 'POST', body)
        self.assertEqual(status, 200)
        self.assertEqual(saved['stage'], 'qualified')
        self.assertEqual(saved['revision'], 1)
        self.assertEqual(saved['history'][0]['type'], 'qualification')
        self.assertEqual(saved['history'][0]['note'], 'TESTONLY заметка')
        self.assertEqual(self.request('/api/leads')[1][0], saved)
        self.assertEqual(self.request('/api/workspace/update', 'POST', body)[0],409)
        for bad in [body|{'revision':1,'stage':'paid'},body|{'revision':1,'sent':True},body|{'revision':1,'priority':'99%'},body|{'revision':True},body|{'revision':1,'note':'x'*2001}]:
            self.assertEqual(self.request('/api/workspace/update','POST',bad)[0],400)
        self.assertEqual(self.request('/api/leads')[1][0],saved)
        self.assertEqual(self.request('/api/workspace/update','POST',body|{'key':'missing','revision':1})[0],404)
        self.assertEqual(self.request('/api/workspace/update','POST',body|{'revision':1},headers={'Origin':'https://evil.invalid'})[0],403)

if __name__ == '__main__': unittest.main()
