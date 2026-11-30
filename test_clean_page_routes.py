"""TESTONLY clean routes: real HTTP, no production state/services."""
import http.client as http_client
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import types
import unittest
import server

SOURCES={'yandex':'/yandex-maps-parser','google':'/google-maps-parser','2gis':'/2gis-parser','avito':'/avito-parser','telegram':'/telegram-parser'}
PAGES=[p+s for p in SOURCES.values() for s in ('','/history','/console')]+['/connections/telegram','/connections/whatsapp','/connections/email','/mailings']

class CleanRoutesHTTP(unittest.TestCase):
 def test_allowlisted_shells_queries_and_rejected_unknown_paths(self):
  with tempfile.TemporaryDirectory(prefix='clean-routes-',dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=types.SimpleNamespace(root=Path(tmp))
   http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
   http.manager=types.SimpleNamespace(store=store)
   http.crm=types.SimpleNamespace(dispatch=lambda *args:False)
   thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
   def request(path,method='GET'):
    conn=http_client.HTTPConnection('127.0.0.1',http.server_port)
    headers={'Origin':'http://127.0.0.1:'+str(http.server_port),'X-Repustar-Request':'1','Content-Type':'application/json'}
    conn.request(method,path,body='{}' if method=='POST' else None,headers=headers)
    response=conn.getresponse();result=(response.status,response.read(),response.getheader('Location'));conn.close();return result
   try:
    shell=(Path(__file__).parent/'web/simple-parser.html').read_bytes()
    for path in PAGES:
     for suffix in ('','?job='+'a'*32+'&return=https://evil.invalid'):
      with self.subTest(path=path+suffix):
       status,body,redirect=request(path+suffix);self.assertEqual(status,200);self.assertEqual(body,shell);self.assertIsNone(redirect)
     self.assertNotEqual(request(path,'POST')[0],200)
    for path in ['/unknown','/google-maps-parser/nope','/connections/evil','/mailings/extra','/google-maps-parser/','/../server.py','/%2f%2fevil.invalid']:
     self.assertEqual(request(path)[0],404,path)
    for path,name in [('/crm','crm.html'),('/workspace','index.html')]:
     self.assertEqual(request(path)[1],(Path(__file__).parent/'web'/name).read_bytes())
    self.assertEqual(list(Path(tmp).iterdir()),[])
   finally:http.shutdown();thread.join();http.server_close()
