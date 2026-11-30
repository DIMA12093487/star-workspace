"""Offline selected-export contract tests. No production data or transport."""
import copy
import csv
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from google_export import GoogleExportService, GoogleExportError

A='a'*32
B='b'*32
C='c'*32

def row(key,name):
    return dict(key=key,name=name,phones=['+79990000000'],rating=3.5,reviews=10,secret='HIDDEN')

class Fixture:
    def __init__(self,path):
        self.path=Path(path)  # Match Store's passive saved-contact projection contract.
        self.lock=threading.RLock();self.db=sqlite3.connect(self.path/'test.sqlite',check_same_thread=False)
        self.db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,data TEXT)')
        self.db.execute('CREATE TABLE leads(id TEXT PRIMARY KEY,data TEXT)')
        self.data={A:dict(id=A,created_at='2026-01-01',results=[row('same','=OLD'),row('only','Only'),row('excluded','Excluded')|{'excluded':True}],rejected_samples=[row('rejected','Rejected')]),B:dict(id=B,created_at='2026-02-01',results=[row('same','=NEW')]),C:dict(id=C,created_at='2026-03-01',results=[row('same','UNSELECTED')])}
        for k,v in self.data.items():self.db.execute('INSERT INTO jobs VALUES (?,?)',(k,json.dumps(v)))
        self.db.execute('INSERT INTO leads VALUES (?,?)',('lead','{"untouched":true}'));self.db.commit()
    def get(self,jid):
        r=self.db.execute('SELECT data FROM jobs WHERE id=?',(jid,)).fetchone()
        if not r:raise KeyError(jid)
        return json.loads(r[0])
    def saved(self):return [self.db.execute('SELECT * FROM '+table+' ORDER BY id').fetchall() for table in ('jobs','leads')]

class SelectedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='selected-TESTONLY-');self.store=Fixture(self.tmp.name)
    def tearDown(self):self.store.db.close();self.tmp.cleanup()
    def test_selected_snapshot_newest_only_among_selected(self):
        import selection_exports as s
        before=self.store.saved()
        refs=[{'job_id':A,'key':'same'},{'job_id':A,'key':'same'},{'job_id':B,'key':'same'}]
        snap=s.selected_snapshot(self.store,refs)
        self.assertEqual([r['name'] for r in snap['results']],['=NEW'])
        self.assertEqual(snap['selected_origins']['same'],[{'job_id':A,'key':'same'},{'job_id':B,'key':'same'}])
        self.assertEqual(self.store.saved(),before)
        self.assertEqual(s.selected_snapshot(self.store,refs[:1])['results'][0]['name'],'=OLD')

    def test_validation_and_unknown_fail_closed(self):
        import selection_exports as s
        valid={'format':'json','selection':[{'job_id':A,'key':'only'}]}
        bad=[None,{},valid|{'rows':[]},valid|{'format':True},valid|{'selection':[]},valid|{'selection':[{'job_id':A,'key':''}]},valid|{'selection':[{'job_id':A,'key':'only','rows':[]}]},valid|{'selection':[{'job_id':'x','key':'only'}]},valid|{'selection':[{'job_id':A,'key':1}]},valid|{'selection':[{'job_id':A,'key':'only'}]*5001}]
        for body in bad:
            with self.subTest(body=str(body)[:100]),self.assertRaises(ValueError):s.validate_request(body)
        self.assertEqual(len(s.validate_request(valid|{'selection':valid['selection']*5000})[1]),1)
        for jid,key in [('d'*32,'only'),(A,'missing'),(A,'excluded'),(A,'rejected')]:
            with self.subTest(key=key),self.assertRaises(KeyError):s.selected_snapshot(self.store,valid['selection']+[{'job_id':jid,'key':key}])

    def test_subset_each_format_guards_and_projection(self):
        import selection_exports as s
        from openpyxl import load_workbook
        snap=s.selected_snapshot(self.store,[{'job_id':A,'key':'same'}])
        data,mime,name=s.export_selected(snap,'json');j=json.loads(data)
        self.assertEqual(len(j['results']),1);self.assertEqual(j['results'][0]['name'],'=OLD');self.assertNotIn('secret',j['results'][0]);self.assertIn('selected_origins',j)
        data,mime,name=s.export_selected(snap,'csv');rows=list(csv.reader(io.StringIO(data.decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(len(rows),2);self.assertEqual(rows[1][0],"'=OLD");self.assertEqual(rows[1][4],"'+79990000000")
        data,mime,name=s.export_selected(snap,'xlsx');wb=load_workbook(io.BytesIO(data));ws=wb.active
        self.assertEqual(ws.max_row,2);self.assertEqual(ws['A2'].value,'=OLD');self.assertEqual(ws['A2'].data_type,'s');self.assertEqual(ws['E2'].value,'+79990000000');wb.close()

    def transport(self,request):
        self.calls.append(request['action'])
        if request['action']=='create':
            self.document=copy.deepcopy(request['payload'])|{'spreadsheetId':'TEST_SELECTED_SHEET_1234567890'}
            return {'spreadsheetId':self.document['spreadsheetId']}
        return self.document

    def test_google_selected_durable_cache_content_and_full_job(self):
        self.calls=[];service=GoogleExportService(self.store,transport=self.transport)
        refs=[{'job_id':A,'key':'same'}];before=self.store.saved()
        first=service.export_selected(refs)
        self.store.db.close();self.store.db=sqlite3.connect(Path(self.tmp.name)/'test.sqlite',check_same_thread=False)
        second=GoogleExportService(self.store,transport=self.transport).export_selected(refs*2)
        self.assertTrue(first['verified']);self.assertFalse(first['cached']);self.assertTrue(second['cached']);self.assertEqual(first['rows'],1)
        self.assertEqual(self.calls,['create','read','read']);self.assertEqual(self.store.saved(),before)
        self.store.db.execute('UPDATE jobs SET data=? WHERE id=?',(json.dumps(self.store.data[A]|{'results':[row('same','Changed')]}),A));self.store.db.commit()
        self.assertFalse(service.export_selected(refs)['cached']);self.assertEqual(self.calls.count('create'),2)
        self.assertTrue(service.export(B)['verified'])

    def test_google_unknown_never_duplicates_even_after_reopen(self):
        calls=[]
        def uncertain(request):calls.append(request['action']);raise TimeoutError()
        refs=[{'job_id':A,'key':'only'}]
        for n in range(2):
            with self.assertRaises(GoogleExportError):GoogleExportService(self.store,transport=uncertain).export_selected(refs)
            self.store.db.close();self.store.db=sqlite3.connect(Path(self.tmp.name)/'test.sqlite',check_same_thread=False)
        self.assertEqual(calls,['create'])

    def test_google_unknown_selection_does_not_create(self):
        self.calls=[];service=GoogleExportService(self.store,transport=self.transport)
        before=self.store.saved()
        with self.assertRaises(KeyError):service.export_selected([{'job_id':A,'key':'only'},{'job_id':A,'key':'missing'}])
        self.assertEqual(self.calls,[]);self.assertEqual(self.store.saved(),before)

    def test_google_readback_failure_retries_read_only_and_shared_lock(self):
        self.calls=[]
        def transport(request):
            response=self.transport(request)
            if request['action']=='read' and self.calls.count('read')==1:
                response=copy.deepcopy(response);response['sheets'][0]['data'][0]['rowData'][1]['values'][0]['userEnteredValue']={'stringValue':'WRONG'}
            return response
        service=GoogleExportService(self.store,transport=transport)
        refs=[{'job_id':A,'key':'only'}]
        with self.assertRaises(GoogleExportError):service.export_selected(refs)
        self.assertTrue(service.export_selected(refs)['cached']);self.assertEqual(self.calls,['create','read','read'])
        from server import Conflict
        self.assertTrue(service.lock.acquire(False))
        try:
            with self.assertRaises(Conflict):GoogleExportService(self.store,transport=transport).export_selected(refs)
        finally:service.lock.release()


if __name__=='__main__':unittest.main()
