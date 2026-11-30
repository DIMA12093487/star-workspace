"""Loopback validation is read-only: no jobs, DB, source or message calls."""
import json
import threading
import unittest
from types import SimpleNamespace
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import server

class ValidationHTTP(unittest.TestCase):
    def setUp(self):
        self.http=server.LocalServer(('127.0.0.1',0),server.Handler)
        self.http.manager=SimpleNamespace(store=object())
        self.http.crm=SimpleNamespace(dispatch=lambda handler,write:False)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.http.server_port)
    def tearDown(self):
        self.http.shutdown();self.thread.join();self.http.server_close()
    def post(self,body,origin=True):
        headers={'Content-Type':'application/json','X-Repustar-Request':'1'}
        if origin:headers['Origin']=self.base
        request=Request(self.base+'/api/settings/validate',json.dumps(body).encode(),headers)
        try:
            with urlopen(request) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,json.load(error)
    def test_empty_and_missing_intent_normalize_without_starting_job(self):
        for raw in ({'city':'Москва'},{'city':'Москва','queries':[],'query':'','phone_required':True}):
            status,result=self.post({'settings':raw})
            self.assertEqual(status,200,result)
            self.assertEqual(result['settings']['queries'],[])
            self.assertEqual(result['niche_count'],0)
            self.assertTrue(result['category_unrestricted'])
    def test_selected_cap_unsafe_inputs_and_same_origin_still_enforced(self):
        status,result=self.post({'settings':{'city':'Москва','queries':['A','B']}})
        self.assertEqual(status,200);self.assertEqual(result['niche_count'],2)
        for settings in ({'city':'Москва','queries':['A']*21},{'city':'Москва','queries':None},{'city':'Москва','query':None},{'city':'Москва','query':'https://bad.example'},{'city':''}):
            self.assertEqual(self.post({'settings':settings})[0],400)
        self.assertEqual(self.post({'settings':{'city':'Москва'}},origin=False)[0],403)
        self.assertEqual(self.post({'settings':{'city':'Москва'},'unexpected':True})[0],400)

if __name__=='__main__':unittest.main()
