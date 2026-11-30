"""TESTONLY finite loopback HTTP flows in isolated workspaces."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
import server


class CRMHTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = server.Store(self.tmp.name)
        self.manager = server.Manager(self.store)
        self.http = server.make_server(self.manager, 0)
        self.thread = threading.Thread(target=self.http.serve_forever)
        self.thread.start()
        self.cookie = ''
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.http.shutdown(); self.http.server_close(); self.thread.join(3)
        self.manager.close(); self.store.close(); self.tmp.cleanup()

    def request(self, path, body=None, cookie=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=30)
        h = {'Origin': 'http://127.0.0.1:' + str(self.http.server_port),
             'X-Repustar-Request': '1', 'Content-Type': 'application/json',
             'Cookie': self.cookie if cookie is None else cookie}
        h.update(headers or {})
        conn.request('GET' if body is None else 'POST', path,
                     None if body is None else json.dumps(body).encode(), h)
        res = conn.getresponse(); raw = res.read(); hs = dict(res.getheaders()); conn.close()
        data = json.loads(raw) if 'application/json' in hs.get('Content-Type', '') else raw
        return res.status, data, hs

    def setup_owner(self):
        status, data, hs = self.request('/api/crm/auth/setup',
            {'login': 'TESTONLY-owner', 'password': 'TESTONLY-password-123!', 'name': 'TESTONLY Owner'})
        self.assertEqual(status, 200, data)
        self.cookie = hs['Set-Cookie'].split(';')[0]
        return data, hs

    def test_local_owner_then_setup_gates_every_legacy_api(self):
        status, data, _ = self.request('/api/crm/session')
        self.assertEqual(status, 200)
        self.assertEqual(data['auth_mode'], 'local_owner')
        self.assertTrue(data['setup_required'])
        self.assertEqual(data['actor']['id'], 'local-owner')
        self.assertEqual(self.request('/api/jobs')[0], 200)
        self.assertEqual(self.request('/api/crm/users/invite', {'login': 'test', 'name': 'test'})[0], 409)
        data, hs = self.setup_owner()
        self.assertEqual(data['actor']['id'], 'local-owner')
        self.assertIn('HttpOnly', hs['Set-Cookie']); self.assertIn('SameSite=Strict', hs['Set-Cookie'])
        self.assertEqual(self.request('/api/crm/workspace')[1]['employees'][0]['name'],'TESTONLY Owner')
        self.assertEqual(self.request('/api/jobs', cookie='')[0], 401)
        self.assertEqual(self.request('/api/jobs')[0], 200)
        self.assertEqual(self.request('/api/crm/auth/setup', {'login':'other','password':'TESTONLY-password-123!','name':'x'})[0], 409)
        self.assertEqual(self.request('/api/crm/auth/logout', {})[0], 200)
        self.assertEqual(self.request('/api/jobs')[0], 401)
        status, data, hs = self.request('/api/crm/auth/login', {'login':'TESTONLY-owner','password':'TESTONLY-password-123!'})
        self.assertEqual(status, 200)
        self.assertEqual(data['actor']['role'], 'owner')


    def test_source_sync_copies_cached_trusted_rows_only_never_google(self):
        import test_google_base, maps_reader as m
        self.setup_owner()
        self.assertEqual(self.request('/api/crm/source-sync', {})[0],400)
        self.store.base.reader=lambda:test_google_base.grid()
        self.assertEqual(self.store.base.refresh()['state'],'ready')
        self.store.base.reader=lambda:(_ for _ in ()).throw(AssertionError('source-sync must not read Google'))
        self.assertEqual(self.request('/api/crm/source-sync', {'fresh':True})[0],400)
        status, first, _ = self.request('/api/crm/source-sync', {})
        self.assertEqual(status,200,first)
        self.assertEqual(first, {'created':1,'updated':0,'duplicates':0})
        self.assertEqual(len(self.request('/api/crm/workspace')[1]['customers']),1)
        customer = self.request('/api/crm/workspace')[1]['customers'][0]
        self.assertEqual(customer['source_status'],'TESTONLY existing client')
        self.assertEqual(customer['origin'],'google_base')
        self.assertEqual(customer['source_fields']['Примечание'],'TESTONLY note @not_a_contact')
        self.assertEqual(self.request('/api/crm/source-sync', {})[1]['created'],0)
        job=self.store.create({'kind':'maps','settings':{'query':'цветы','city':'Москва'}})
        reader=m.Reader(fetch=lambda u:json.dumps([__import__('test_maps_reader').row()]),sheets=lambda:set())
        self.store.update(job['id'],reader.run(job['settings'],lambda x:None,threading.Event()))
        self.store.import_leads({'job_id':job['id'],'keys':['org:101']})
        merged=self.request('/api/crm/source-sync', {})[1]
        self.assertEqual(merged['created'],1); self.assertEqual(merged['updated'],0)
        self.assertEqual(merged['duplicates'],len(self.store.base.snapshot()['rows'])+len(self.store.leads())-merged['created'])
        self.assertEqual(len(self.request('/api/crm/workspace')[1]['customers']),2)
        repeat=self.request('/api/crm/source-sync', {})[1]
        self.assertEqual((repeat['created'],repeat['updated']),(0,0))
        users_before=len(self.request('/api/crm/workspace')[1]['customers'])
        invite=self.request('/api/crm/users/invite',{'login':'TESTONLY-sync','name':'TESTONLY'})[1]
        status,_,hs=self.request('/api/crm/auth/accept-invite',{'token':invite['invite_path'].split('=',1)[1],'password':'TESTONLY-manager-123!'})
        self.assertEqual(status,200); self.cookie=hs['Set-Cookie'].split(';')[0]
        self.assertEqual(self.request('/api/crm/source-sync', {})[0],403)
        self.assertEqual(self.request('/api/crm/reports/import', {})[0],403)
        self.assertEqual(self.request('/api/crm/workspace')[1]['customers'],[])

    def test_setup_race_and_restart_persistent_gate_session_expiry(self):
        from concurrent.futures import ThreadPoolExecutor
        payload = {'login':'TESTONLY-owner','password':'TESTONLY-password-123!','name':'TESTONLY Owner'}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.request('/api/crm/auth/setup',payload),range(2)))
        self.assertEqual(sorted(r[0] for r in results),[200,409])
        self.cookie = next(r[2]['Set-Cookie'].split(';')[0] for r in results if r[0]==200)
        self.http.shutdown(); self.http.server_close(); self.thread.join(3)
        self.manager.close(); self.store.close()
        self.store = server.Store(self.tmp.name); self.manager = server.Manager(self.store)
        self.http = server.make_server(self.manager,0)
        self.thread = threading.Thread(target=self.http.serve_forever); self.thread.start()
        self.assertEqual(self.request('/api/crm/session',cookie='')[1]['auth_mode'],'login_required')
        self.assertEqual(self.request('/api/base',cookie='')[0],401)
        self.assertEqual(self.request('/api/jobs')[0],200)
        with self.store.lock, self.store.db:
            self.store.db.execute('UPDATE crm_auth_sessions SET expires=0')
        self.assertEqual(self.request('/api/jobs')[0],401)
        self.assertEqual(self.request('/api/crm/session')[1]['auth_mode'],'login_required')

    def test_expired_replaced_invites_and_persistent_bruteforce_gate(self):
        self.setup_owner()
        invite = self.request('/api/crm/users/invite',{'login':'TESTONLY-expired','name':'TESTONLY'})[1]
        old = invite['invite_path'].split('=',1)[1]
        new = self.request('/api/crm/users/invite',{'login':'TESTONLY-expired','name':'TESTONLY'})[1]['invite_path'].split('=',1)[1]
        self.assertNotEqual(old,new)
        self.assertEqual(self.request('/api/crm/auth/accept-invite',{'token':old,'password':'TESTONLY-password-123!'})[0],409)
        with self.store.lock, self.store.db:
            self.store.db.execute('UPDATE crm_auth_invites SET expires=0')
        self.assertEqual(self.request('/api/crm/auth/accept-invite',{'token':new,'password':'TESTONLY-password-123!'})[0],409)
        with self.store.lock:
            serialized = str(self.store.db.execute('SELECT * FROM crm_auth_invites').fetchall())
            self.assertNotIn(new,serialized)
            self.assertNotIn('TESTONLY-password-123!',str(self.store.db.execute('SELECT * FROM crm_auth_users').fetchall()))
        for _ in range(8):
            self.assertEqual(self.request('/api/crm/auth/login',{'login':'TESTONLY-owner','password':'wrong'})[0],401)
        self.assertEqual(self.request('/api/crm/auth/login',{'login':'TESTONLY-owner','password':'TESTONLY-password-123!'})[0],429)
        from crm_auth import Auth
        self.http.crm.auth = Auth(self.store)
        self.assertEqual(self.request('/api/crm/auth/login',{'login':'TESTONLY-owner','password':'TESTONLY-password-123!'})[0],429)

    def test_csrf_and_host_guards_cover_setup_login_invite_logout(self):
        for headers in ({'Origin':'http://evil.test'}, {'X-Repustar-Request':''}, {'Origin':''}, {'Host':'evil.test'}):
            self.assertEqual(self.request('/api/crm/auth/setup',{'login':'TESTONLY-owner','password':'TESTONLY-password-123!','name':'TESTONLY'},headers=headers)[0],403)
        self.assertTrue(self.request('/api/crm/session')[1]['setup_required'])
        self.setup_owner()
        for path, body in (('/api/crm/auth/login',{'login':'TESTONLY-owner','password':'TESTONLY-password-123!'}),('/api/crm/users/invite',{'login':'TESTONLY-manager','name':'TESTONLY'}),('/api/crm/auth/logout',{})):
            self.assertEqual(self.request(path,body,headers={'Origin':'http://evil.test'})[0],403)
        self.assertEqual(self.request('/api/jobs')[0],200)

    def test_authenticated_search_entry_redirects_to_login_without_dead_end(self):
        self.setup_owner()
        status, _, hs = self.request('/', cookie='')
        self.assertEqual(status,303)
        self.assertEqual(hs['Location'],'/crm')
        self.assertEqual(self.request('/')[0],200)

    def test_document_config_issuer_and_missing_fields_http(self):
        self.setup_owner()
        status, config, _ = self.request('/api/crm/documents/config')
        self.assertEqual(status,200,config)
        self.assertFalse(config['templates'][0]['approved'])
        self.assertEqual(self.request('/api/crm/documents/issuer', {'legal_name':'TESTONLY'})[0],200)
        self.assertEqual(self.request('/api/crm/documents/config')[1]['issuer']['legal_name'],'TESTONLY')

    def test_workspace_customer_scope_conflict_and_strict_routes(self):
        self.setup_owner(); owner_cookie = self.cookie
        status, created, _ = self.request('/api/crm/customers/create', {'name':'TESTONLY Private'})
        self.assertEqual(status,200,created)
        customer = created['customer']
        self.assertEqual(self.request('/api/crm/workspace')[1]['customers'][0]['id'],customer['id'])
        self.assertEqual(self.request('/api/crm/customers/update', {'id':customer['id'],'revision':99,'name':'stale'})[0],409)
        self.assertEqual(self.request('/api/crm/customers/create', {'name':'x','actor':{'role':'owner'}})[0],400)
        invite = self.request('/api/crm/users/invite', {'login':'TESTONLY-manager','name':'TESTONLY Manager'})[1]
        token = invite['invite_path'].split('=',1)[1]
        status, accepted, hs = self.request('/api/crm/auth/accept-invite', {'token':token,'password':'TESTONLY-manager-123!'})
        self.assertEqual(status,200,accepted); self.cookie = hs['Set-Cookie'].split(';')[0]
        self.assertEqual(self.request('/api/crm/workspace')[1]['customers'],[])
        self.assertEqual(self.request('/api/crm/customers/update', {'id':customer['id'],'revision':0,'notes':'forged'})[0],403)
        self.assertEqual(self.request('/api/crm/payments/record', {})[0],403)
        self.assertEqual(self.request('/api/crm/source-sync', {})[0],403)
        self.assertEqual(self.request('/api/crm/reports/import', {})[0],403)
        self.assertEqual(self.request('/api/crm/source-sync',cookie=owner_cookie)[0],404)
        self.assertEqual(self.request('/api/crm/source-sync', {},cookie=owner_cookie)[0],400)
        for path in ('/crm','/crm.html','/crm-app.js','/crm.css'):
            # UI files belong to another worker; check once installed.
            if (Path(__file__).parent/'web'/({'/crm':'crm.html'}.get(path,path.lstrip('/')))).exists():
                self.assertEqual(self.request(path,cookie='')[0],200,path)
        for path in ('/crm/../server.py','/api/crm/documents/../../workspace.sqlite3/download','/api/crm/workspace?actor=owner'):
            self.assertEqual(self.request(path)[0],404,path)

    def test_invite_single_use_manager_cannot_bypass_legacy_and_revocation(self):
        self.setup_owner(); owner_cookie = self.cookie
        status, invite, _ = self.request('/api/crm/users/invite', {'login':'TESTONLY-manager','name':'TESTONLY Manager'})
        self.assertEqual(status, 200, invite)
        self.assertTrue(invite['invite_path'].startswith('/crm#invite='))
        token = invite['invite_path'].split('=',1)[1]
        self.assertEqual(self.request('/api/crm/users/invite', {'login':'bad','name':'bad','role':'owner'})[0],400)
        status, accepted, hs = self.request('/api/crm/auth/accept-invite', {'token':token,'password':'TESTONLY-manager-123!'})
        self.assertEqual(status, 200, accepted)
        self.cookie = hs['Set-Cookie'].split(';')[0]
        self.assertEqual(accepted['actor']['role'],'manager')
        uid = accepted['actor']['id']; self.assertNotEqual(uid,'local-owner')
        self.assertEqual(self.request('/api/crm/auth/accept-invite', {'token':token,'password':'TESTONLY-manager-123!'})[0],409)
        for path in ('/api/jobs','/api/leads','/api/base','/api/test-chat','/api/connections'):
            self.assertEqual(self.request(path)[0],403,path)
        for path in ('/api/jobs','/api/base/refresh','/api/test-chat/send','/api/connections/check','/api/workspace/update'):
            self.assertEqual(self.request(path,{})[0],403,path)
        self.assertEqual(self.request('/api/crm/users')[0],403)
        self.assertEqual(self.request('/api/crm/users/invite', {'login':'test','name':'test'})[0],403)
        status, users, _ = self.request('/api/crm/users', cookie=owner_cookie)
        self.assertEqual(status,200); self.assertEqual(len(users['users']),2)
        self.assertNotIn('password',json.dumps(users)); self.assertNotIn(token,json.dumps(users))
        self.assertEqual(self.request('/api/crm/users/revoke', {'id':uid}, cookie=owner_cookie)[0],200)
        self.assertEqual(self.request('/api/crm/session')[1]['auth_mode'],'login_required')
        self.assertEqual(self.request('/api/crm/auth/login', {'login':'TESTONLY-manager','password':'TESTONLY-manager-123!'})[0],401)


if __name__ == '__main__': unittest.main()
