"""TESTONLY: account connection routes never access live accounts."""
import json,sys,types,unittest
from unittest.mock import patch
import server
from test_selected_exports_http import Connection

class Routes(unittest.TestCase):
 def request(self,path,method='GET',body=None,protected=True,site=None):
  calls=[]
  def snapshot(): return {'provider':'telegram','phase':'qr_ready','message':'Сканируйте QR','outbound_allowed':True,'secret':'TESTONLY_SECRET','username':'test_fixture'}
  service=types.SimpleNamespace(status=lambda:snapshot(),start=lambda:(calls.append('start') or snapshot()),cancel=lambda:(calls.append('cancel') or snapshot()),password=lambda v:(calls.append('password') or snapshot()),qr_png=lambda:b'\x89PNG\r\n\x1a\nTESTONLY')
  raw=json.dumps(body).encode() if body is not None else b''
  headers='Host: 127.0.0.1:8766\r\n'
  if site:headers+='Sec-Fetch-Site: '+site+'\r\n'
  if method=='POST':
   headers+='Content-Type: application/json\r\nContent-Length: '+str(len(raw))+'\r\n'
   if protected:headers+='Origin: http://127.0.0.1:8766\r\nX-Repustar-Request: 1\r\n'
  conn=Connection((method+' '+path+' HTTP/1.1\r\n'+headers+'\r\n').encode()+raw)
  fake=types.SimpleNamespace(server_port=8766,manager=types.SimpleNamespace(store=object()),crm=types.SimpleNamespace(dispatch=lambda *a:False))
  with patch.dict(sys.modules,{'account_telegram':service,'account_whatsapp':service}):server.Handler(conn,('127.0.0.1',1),fake)
  head,data=conn.output.getvalue().split(b'\r\n\r\n',1)
  return int(head.split()[1]),data,head,calls
 def test_passive_status_sanitized_and_never_starts(self):
  code,raw,headers,calls=self.request('/api/account-connections/telegram/status')
  self.assertEqual(code,200);data=json.loads(raw);self.assertEqual(data['phase'],'qr_ready');self.assertFalse(data['outbound_allowed']);self.assertNotIn(b'TESTONLY_SECRET',raw);self.assertEqual(calls,[]);self.assertIn(b'no-store',headers)
 def test_only_explicit_protected_start(self):
  for provider in ['telegram','whatsapp']:
   code,raw,_,calls=self.request('/api/account-connections/'+provider+'/start','POST',{})
   self.assertEqual(code,200);self.assertEqual(calls,['start']);self.assertEqual(json.loads(raw)['provider'],provider)
  self.assertEqual(self.request('/api/account-connections/telegram/start','POST',{},False)[0],403)
 def test_no_unexpected_configuration_or_password_for_whatsapp(self):
  for route,body in [('telegram/start',{'path':'TESTONLY'}),('whatsapp/password',{'password':'TESTONLY'}),('telegram/password',{'password':5}),('telegram/password',{'password':'x'*4097})]:
   code,_,_,calls=self.request('/api/account-connections/'+route,'POST',body)
   self.assertEqual(code,400);self.assertEqual(calls,[])
 def test_password_is_not_returned(self):
  code,raw,_,calls=self.request('/api/account-connections/telegram/password','POST',{'password':'TESTONLY_PASSWORD'})
  self.assertEqual(code,200);self.assertEqual(calls,['password']);self.assertNotIn(b'TESTONLY_PASSWORD',raw)
 def test_cross_site_qr_and_status_forbidden(self):
  for suffix in ['status','qr.png']:
   self.assertEqual(self.request('/api/account-connections/telegram/'+suffix,site='cross-site')[0],403)
 def test_qr_image_response_no_token_json(self):
  code,raw,headers,_=self.request('/api/account-connections/telegram/qr.png')
  self.assertEqual(code,200);self.assertTrue(raw.startswith(b'\x89PNG'));self.assertIn(b'image/png',headers)
if __name__=='__main__':unittest.main()
