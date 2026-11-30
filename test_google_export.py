"""Offline TESTONLY checks; no account/network access."""
import importlib.util
import json
import unittest
import tempfile
from pathlib import Path
import test_parser_exports as fixture_exports

class GooglePayloadTests(unittest.TestCase):
    def test_native_cells_keep_text_numbers_and_exclude_unknown_fields(self):
        self.assertIsNotNone(importlib.util.find_spec('google_export'),'Google export module is required')
        import google_export as g
        job=fixture_exports.ExportTests().job();job['secret']='TOPSECRET';job['results'].append({'name':'EXCLUDED','excluded':True})
        payload=g.create_payload(job)
        sheet=payload['sheets'][0];rows=sheet['data'][0]['rowData'];cells=rows[1]['values']
        self.assertEqual(len(rows),2);self.assertEqual(len(rows[0]['values']),14)
        self.assertEqual(cells[0]['userEnteredValue'],{'stringValue':'=1+1'})
        self.assertTrue(cells[4]['userEnteredValue']['stringValue'].startswith('+'))
        self.assertEqual(cells[7]['userEnteredValue'],{'numberValue':0})
        self.assertEqual(cells[8]['userEnteredValue'],{'numberValue':0})
        self.assertNotIn('TOPSECRET',json.dumps(payload));self.assertNotIn('formulaValue',json.dumps(payload))
        self.assertEqual(sheet['properties']['gridProperties']['frozenRowCount'],1)
        self.assertEqual(sheet['basicFilter']['range']['endRowIndex'],2)
        self.assertNotIn('permissions',payload)

class GoogleServiceTests(unittest.TestCase):
    def test_uncertain_create_is_not_automatically_repeated(self):
        import google_export as g,server
        with tempfile.TemporaryDirectory() as tmp:
            store=server.Store(Path(tmp))
            try:
                j=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}});store.update(j['id'],{'status':'completed','results':fixture_exports.ExportTests().job()['results']})
                calls=[]
                def transport(request):calls.append(request['action']);raise TimeoutError('TESTONLY')
                service=g.GoogleExportService(store,transport=transport)
                with self.assertRaises(g.GoogleExportError):service.export(j['id'])
                with self.assertRaises(g.GoogleExportError):g.GoogleExportService(store,transport=transport).export(j['id'])
                self.assertEqual(calls,['create'])
            finally:store.close()

    def test_failed_readback_reuses_created_id_and_never_overwrites_edits(self):
        import google_export as g,server
        with tempfile.TemporaryDirectory() as tmp:
            store=server.Store(Path(tmp))
            try:
                j=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}});store.update(j['id'],{'status':'completed','results':fixture_exports.ExportTests().job()['results']})
                calls=[];created={};sid='TESTONLY_google_sheet_00000000001';mode=['timeout']
                def transport(request):
                    calls.append(request['action'])
                    if request['action']=='create':created.update(request['payload']);return {'spreadsheetId':sid}
                    if mode[0]=='timeout':raise TimeoutError('TESTONLY')
                    result=json.loads(json.dumps({'spreadsheetId':sid,'properties':created['properties'],'sheets':created['sheets']}))
                    if mode[0]=='edited':result['sheets'][0]['data'][0]['rowData'][1]['values'][0]['userEnteredValue']={'formulaValue':'=1+1'}
                    return result
                service=g.GoogleExportService(store,transport=transport)
                with self.assertRaises(g.GoogleExportError):service.export(j['id'])
                mode[0]='good';self.assertTrue(service.export(j['id'])['cached'])
                mode[0]='edited'
                with self.assertRaises(g.GoogleExportError):service.export(j['id'])
                self.assertEqual(calls,['create','read','read','read'])
            finally:store.close()

    def test_verified_export_is_reused_after_restart_without_creating_a_second_table(self):
        import google_export as g,server
        self.assertTrue(hasattr(g,'GoogleExportService'),'durable export service is required')
        with tempfile.TemporaryDirectory() as tmp:
            store=server.Store(Path(tmp))
            try:
                j=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
                store.update(j['id'],{'status':'completed','results':fixture_exports.ExportTests().job()['results']})
                calls=[];created={};sid='TESTONLY_google_sheet_00000000001'
                def transport(request):
                    calls.append(request['action'])
                    if request['action']=='create':created.update(request['payload']);return {'spreadsheetId':sid}
                    return {'spreadsheetId':sid,'properties':created['properties'],'sheets':created['sheets']}
                first=g.GoogleExportService(store,transport=transport).export(j['id'])
                self.assertTrue(first['verified']);self.assertFalse(first['cached']);self.assertEqual(first['rows'],1)
                self.assertEqual(first['spreadsheet_id'],sid)
                second=g.GoogleExportService(store,transport=transport).export(j['id'])
                self.assertTrue(second['cached']);self.assertEqual(calls,['create','read','read'])
            finally:store.close()

class GoogleWorkerTests(unittest.TestCase):
    def test_malformed_success_reply_is_uncertain_not_safe_to_recreate(self):
        import google_export as g
        from types import SimpleNamespace
        from unittest.mock import patch
        from contextlib import nullcontext
        creds=SimpleNamespace(valid=True,token='TESTONLY_TOKEN',has_scopes=lambda scopes:True)
        reply=SimpleNamespace(read=lambda limit:b'not JSON')
        with patch('google.oauth2.credentials.Credentials.from_authorized_user_file',return_value=creds),patch('urllib.request.urlopen',return_value=nullcontext(reply)):
            with self.assertRaises(g.GoogleExportError):g._google_request('POST','/v4/spreadsheets',{'properties':{}})

    def test_worker_has_only_create_and_exact_created_sheet_read(self):
        import google_export as g,maps_reader as m
        self.assertTrue(callable(getattr(g,'native',None)),'bounded native worker is required')
        calls=[]
        def api(method,path,body=None):calls.append((method,path,body));return {'spreadsheetId':'TESTONLY_google_sheet_00000000001'}
        body=g.create_payload(fixture_exports.ExportTests().job())
        g.native({'action':'create','payload':body},api=api)
        self.assertEqual(calls[0][0],'POST');self.assertTrue(calls[0][1].startswith('/v4/spreadsheets?'))
        g.native({'action':'read','spreadsheet_id':'TESTONLY_google_sheet_00000000001','row_count':2},api=api)
        self.assertEqual(calls[1][0],'GET')
        for bad in ({'action':'execute'},{'action':'read','spreadsheet_id':m.p.SHEET_ID,'row_count':2},{'action':'read','spreadsheet_id':'https://evil.test','row_count':2},{'action':'read','spreadsheet_id':'TESTONLY_google_sheet_00000000001','row_count':True}):
            with self.assertRaises(ValueError):g.native(bad,api=api)
        self.assertEqual(len(calls),2)

if __name__=='__main__':unittest.main()
