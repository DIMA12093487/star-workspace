"""TESTONLY Google login HTTP boundaries; no Google requests/credentials."""
import json,sys,threading,types,unittest
from unittest.mock import patch
import server
from test_selected_exports_http import Connection

class FakeGoogle:
    def __init__(self):self.starts=0;self.closes=0
    def status(self):return {'phase':'disconnected','connected':False,'message':'TESTONLY raw diagnostic','access_token':'TESTONLY-SECRET','authorization_url':'https://accounts.google.com/o/oauth2/v2/auth?state=TESTONLY'}
    def start(self):
        self.starts+=1
        return {'phase':'waiting','connected':False,'authorization_url':'https://accounts.google.com/o/oauth2/v2/auth?client_id=TESTONLY&state=TESTONLY','refresh_token':'TESTONLY-SECRET'}
    def close(self):self.closes+=1

class AuthRoutes(unittest.TestCase):
    def request(self,path,method='GET',body=None,protected=True,origin=None,service=None):
        service=service or FakeGoogle();raw=json.dumps(body).encode() if body is not None else b''
        headers='Host: 127.0.0.1:8766\r\n'
        if method=='POST':
            headers+='Content-Type: application/json\r\nContent-Length: '+str(len(raw))+'\r\n'
            if protected:headers+='Origin: '+(origin or 'http://127.0.0.1:8766')+'\r\nX-Repustar-Request: 1\r\n'
        elif origin:headers+='Origin: '+origin+'\r\n'
        connection=Connection((method+' '+path+' HTTP/1.1\r\n'+headers+'\r\n').encode()+raw)
        instance=types.SimpleNamespace(server_port=8766,manager=types.SimpleNamespace(store=object()),crm=types.SimpleNamespace(dispatch=lambda *a:False),google_auth=service)
        server.Handler(connection,('127.0.0.1',1),instance)
        head,data=connection.output.getvalue().split(b'\r\n\r\n',1)
        return int(head.split()[1]),json.loads(data),head,service
    def test_status_is_readonly_sanitized_and_never_starts_login(self):
        code,data,headers,service=self.request('/api/google/auth/status')
        self.assertEqual(code,200)
        self.assertEqual(data['phase'],'disconnected');self.assertFalse(data['connected'])
        self.assertEqual(service.starts,0)
        self.assertEqual(set(data),{'phase','connected','message'})
        self.assertNotIn('TESTONLY',json.dumps(data));self.assertIn(b'no-store',headers)
    def test_explicit_protected_start_returns_google_url_only(self):
        code,data,_,service=self.request('/api/google/auth/start','POST',{})
        self.assertEqual(code,200);self.assertEqual(service.starts,1)
        self.assertTrue(data['authorization_url'].startswith('https://accounts.google.com/'))
        self.assertEqual(set(data),{'phase','connected','message','authorization_url'})
        self.assertNotIn('TESTONLY-SECRET',json.dumps(data))
    def test_start_rejects_unprotected_cross_origin_and_browser_supplied_configuration(self):
        for protected,origin,body,status in [(False,None,{},403),(True,'https://example.com',{},403),(True,None,{'scopes':['TESTONLY']},400),(True,None,{'redirect_uri':'https://example.com'},400)]:
            code,_,_,service=self.request('/api/google/auth/start','POST',body,protected,origin)
            self.assertEqual(code,status);self.assertEqual(service.starts,0)
    def test_status_rejects_cross_origin(self):
        self.assertEqual(self.request('/api/google/auth/status',origin='https://example.com')[0],403)
    def test_authorization_url_cannot_point_at_other_origins(self):
        service=FakeGoogle();service.start=lambda:{'phase':'waiting','authorization_url':'https://accounts.google.com.example.com/o/oauth2/v2/auth'}
        code,data,_,_=self.request('/api/google/auth/start','POST',{},service=service)
        self.assertEqual(code,400);self.assertNotIn('authorization_url',data)

class ServiceLifecycle(unittest.TestCase):
    def test_service_lazy_single_instance_closed_with_http_server(self):
        service=FakeGoogle();calls=[]
        def factory():calls.append('constructed');return service
        with patch.dict(sys.modules,{'google_auth_ui':types.SimpleNamespace(GoogleAuthService=factory)}):
            http=server.LocalServer(('127.0.0.1',0),server.Handler)
            try:
                self.assertEqual(calls,[])
                self.assertIs(http.google_auth,service);self.assertIs(http.google_auth,service)
                self.assertEqual(calls,['constructed']);self.assertEqual(service.starts,0)
            finally:http.server_close()
        self.assertEqual(service.closes,1)
if __name__=='__main__':unittest.main()
