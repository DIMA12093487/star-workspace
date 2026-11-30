"""Exercise real HTTP handler using byte streams; no listening socket/network."""
import io
import json
import types
import unittest
from server import Handler
from google_export import GoogleExportService
import test_selected_exports as fixtures
A=fixtures.A

class Connection:
    def __init__(self,data):self.input=io.BytesIO(data);self.output=io.BytesIO()
    def makefile(self,mode,*args):return self.input if mode=='rb' else self.output
    def settimeout(self,value):pass
    def sendall(self,data):self.output.write(data)

class HTTPTests(unittest.TestCase):
    setUp=fixtures.SelectedTests.setUp
    tearDown=fixtures.SelectedTests.tearDown
    transport=fixtures.SelectedTests.transport
    def request(self,body,protected=True,raw=None):
        data=raw if raw is not None else json.dumps(body).encode()
        headers='Host: 127.0.0.1:8766\r\nContent-Type: application/json\r\nContent-Length: '+str(len(data))+'\r\n'
        if protected:headers+='Origin: http://127.0.0.1:8766\r\nX-Repustar-Request: 1\r\n'
        conn=Connection(('POST /api/exports/selected HTTP/1.1\r\n'+headers+'\r\n').encode()+data)
        router=types.SimpleNamespace(dispatch=lambda handler,write:False)
        Handler(conn,('127.0.0.1',1),types.SimpleNamespace(server_port=8766,manager=types.SimpleNamespace(store=self.store),crm=router))
        head,payload=conn.output.getvalue().split(b'\r\n\r\n',1)
        return int(head.split()[1]),head.decode(),payload
    def test_http_each_format_and_unknown_fail_closed(self):
        before=self.store.saved()
        for fmt in ('json','csv','xlsx'):
            status,head,data=self.request({'format':fmt,'selection':[{'job_id':A,'key':'only'}]})
            self.assertEqual(status,200);self.assertIn('Content-Disposition: attachment;',head);self.assertIn('.'+fmt+'"',head)
            self.assertEqual(int(next(x.split(': ',1)[1] for x in head.splitlines() if x.startswith('Content-Length:'))),len(data))
        status,_,_=self.request({'format':'json','selection':[{'job_id':A,'key':'only'},{'job_id':A,'key':'unknown'}]});self.assertEqual(status,404)
        self.assertEqual(self.store.saved(),before)
    def test_http_guards_and_strict_schema(self):
        body={'format':'json','selection':[{'job_id':A,'key':'only'}]}
        self.assertEqual(self.request(body,False)[0],403)
        self.assertEqual(self.request(body|{'results':[]})[0],400)
        self.assertEqual(self.request(body,raw=b'{"format":"csv","format":"json","selection":[]}')[0],400)
    def test_http_google_verified_and_5000_references(self):
        self.calls=[];self.store.google_exports=GoogleExportService(self.store,transport=self.transport)
        body={'format':'google','selection':[{'job_id':A,'key':'only'}]}
        status,_,payload=self.request(body);self.assertEqual(status,200);self.assertTrue(json.loads(payload)['verified'])
        status,_,payload=self.request(body|{'selection':body['selection']*5000});self.assertEqual(status,200);self.assertTrue(json.loads(payload)['cached']);self.assertEqual(self.calls,['create','read','read'])

if __name__=='__main__':unittest.main()
