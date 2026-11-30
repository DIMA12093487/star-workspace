"""Saved-filter naming contract; offline fixtures only."""
import unittest
from exports import export_job
from google_export import create_payload


class ExportTitleTests(unittest.TestCase):
    def job(self, **settings):
        return {'id': 'a'*32, 'settings': {'city':'Москва', 'query':'мебель',
                'rating_enabled':True, 'rating_min':0, 'rating_max':3.9,
                'telegram_required':True, 'whatsapp_required':True, **settings},
                'results':[{'name':'Компания'}]}

    def test_saved_filters_name_both_new_google_table_and_download(self):
        job=self.job()
        expected='Москва — мебель — рейтинг до 3,9 — TG или WA'
        self.assertEqual(create_payload(job)['properties']['title'], expected)
        self.assertEqual(export_job(job,'csv')[2], expected+'.csv')
        self.assertEqual(create_payload(job)['sheets'][0]['properties']['title'],'Результаты')

    def test_disabled_filters_and_empty_queries_do_not_invent_a_niche(self):
        from export_titles import export_title
        job=self.job(query='stale ignored',queries=[],rating_enabled=False,
                     telegram_required=False,whatsapp_required=False,
                     site_enabled=False,site_mode='without')
        self.assertEqual(export_title(job),'Москва — Организации')
        self.assertEqual(export_title({'results':[]}),'Организации')

    def test_many_queries_are_concise_and_deterministic(self):
        from export_titles import export_title
        job=self.job(queries=['мебель','кухни','шкафы','мебель','диваны'])
        self.assertEqual(export_title(job),'Москва — мебель, кухни, ещё 2 — рейтинг до 3,9 — TG или WA')
        self.assertEqual(export_title(job),export_title(job))
        long=self.job(city='Г'*200,queries=['М'*200]*2)
        self.assertLessEqual(len(export_title(long)),110)
        self.assertIn('рейтинг до 3,9',export_title(long))
        self.assertIn('TG или WA',export_title(long))
        many=self.job(city='Г'*120,queries=['м'*120,'к'*120,'ш'*120,'д'*120],
                      vk_required=True,email_required=True,phone_required=True)
        self.assertIn('ещё 2',export_title(many))
        self.assertIn('рейтинг до 3,9',export_title(many))

    def test_enabled_bounds_contact_logic_and_site_phone(self):
        from export_titles import export_title
        job=self.job(rating_min=2.5,rating_max=5,message_match='all',
                     vk_required=True,email_required=True,phone_required=True,
                     site_enabled=True,site_mode='without',include_moscow_region=True)
        title=export_title(job)
        self.assertIn('Москва и МО',title)
        self.assertIn('рейтинг от 2,5',title)
        self.assertIn('TG + WA + VK + email',title)
        self.assertIn('телефон',title)
        self.assertIn('без сайта',title)
        self.assertIn('рейтинг 2–4',export_title(self.job(rating_min=2,rating_max=4)))
        self.assertNotIn('рейтинг',export_title(self.job(rating_min=0,rating_max=5)))

    def test_windows_safe_names_and_reserved_devices(self):
        from export_titles import export_title
        job=self.job(city=' .. /Москва:',query='мебель<>:"/\\\\|?*\r\n. ')
        title=export_title(job)
        filename=export_job(job,'csv')[2]
        self.assertNotRegex(filename,r'[<>:"/\\\\|?*\x00-\x1f\x7f]')
        self.assertNotIn('\n',title)
        self.assertFalse(filename.rsplit('.',1)[0].endswith((' ','.')))
        self.assertLessEqual(len(filename.rsplit('.',1)[0]),100)
        for device in ('CON','prn','AUX','nul','COM1','lpt9','CON.txt'):
            bare={'id':'ok','settings':{'query':device},'results':[]}
            self.assertTrue(export_job(bare,'json')[2].startswith('_'))


class SelectedTitleTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from test_selected_exports import Fixture
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Fixture(self.tmp.name)

    def tearDown(self):
        self.store.db.close();self.tmp.cleanup()

    def settings(self,jid,settings):
        import json
        job=self.store.get(jid);job['settings']=settings
        self.store.db.execute('UPDATE jobs SET data=? WHERE id=?',(json.dumps(job),jid));self.store.db.commit()

    def test_selected_names_use_saved_search_settings_not_company_categories(self):
        from test_selected_exports import A
        from selection_exports import selected_snapshot,export_selected
        settings=ExportTitleTests().job()['settings']
        self.settings(A,settings)
        snap=selected_snapshot(self.store,[{'job_id':A,'key':'only'}])
        expected='Москва — мебель — рейтинг до 3,9 — TG или WA'
        self.assertEqual(create_payload(snap)['properties']['title'],expected)
        self.assertEqual(export_selected(snap,'csv')[2],expected+'.csv')

    def test_mixed_saved_searches_aggregate_places_queries_and_only_common_filters(self):
        from test_selected_exports import A,B
        from selection_exports import selected_snapshot,export_selected
        base=ExportTitleTests().job()['settings']
        self.settings(A,base|{'telegram_required':True,'whatsapp_required':False,'password':'SECRET'})
        self.settings(B,base|{'city':'Казань','query':'кофейни','rating_max':4.2,
                              'telegram_required':False,'whatsapp_required':True})
        refs=[{'job_id':A,'key':'only'},{'job_id':B,'key':'same'}]
        title=create_payload(selected_snapshot(self.store,refs))['properties']['title']
        for word in ('Москва','Казань','мебель','кофейни','несколько поисков'):self.assertIn(word,title)
        for word in ('рейтинг','TG','WA','SECRET'):self.assertNotIn(word,title)
        self.assertEqual(title,create_payload(selected_snapshot(self.store,list(reversed(refs))))['properties']['title'])
        self.assertNotIn('SECRET',export_selected(selected_snapshot(self.store,refs),'json')[0].decode())

    def test_same_searches_keep_common_filter_name_without_false_multiple_label(self):
        from test_selected_exports import A,B
        from selection_exports import selected_snapshot
        settings=ExportTitleTests().job()['settings']
        self.settings(A,settings);self.settings(B,settings|{'limit':50})
        title=create_payload(selected_snapshot(self.store,[{'job_id':A,'key':'only'},{'job_id':B,'key':'same'}]))['properties']['title']
        self.assertEqual(title,'Москва — мебель — рейтинг до 3,9 — TG или WA')

    def test_unselected_malformed_evidence_does_not_break_selected_naming(self):
        import json
        from test_selected_exports import A
        from selection_exports import selected_snapshot,export_selected
        self.settings(A,ExportTitleTests().job()['settings'])
        job=self.store.get(A);job['results'][0]['evidence']={'not':'a list'}
        self.store.db.execute('UPDATE jobs SET data=? WHERE id=?',(json.dumps(job),A));self.store.db.commit()
        snap=selected_snapshot(self.store,[{'job_id':A,'key':'only'}])
        self.assertIn('Москва — мебель',export_selected(snap,'csv')[2])

    def test_different_other_business_filters_are_still_marked_as_multiple_searches(self):
        from test_selected_exports import A,B
        from selection_exports import selected_snapshot
        settings=ExportTitleTests().job()['settings']
        self.settings(A,settings|{'branches_enabled':True,'branches_min':4})
        self.settings(B,settings|{'branches_enabled':True,'branches_min':10})
        title=create_payload(selected_snapshot(self.store,[{'job_id':A,'key':'only'},{'job_id':B,'key':'same'}]))['properties']['title']
        self.assertIn('несколько поисков',title)
        self.assertIn('рейтинг до 3,9',title)
        self.assertNotIn('филиалы',title)

    def test_selection_names_cannot_be_spoofed_by_request_metadata(self):
        from selection_exports import validate_request
        from test_selected_exports import A
        body={'format':'csv','selection':[{'job_id':A,'key':'only'}]}
        for extra in ({'title':'Spoof'},{'settings':{'city':'Spoof'}},{'filename':'Spoof.csv'}):
            with self.assertRaises(ValueError):validate_request(body|extra)
        body['selection'][0]['title']='Spoof'
        with self.assertRaises(ValueError):validate_request(body)


class UnicodeDownloadHTTPTests(unittest.TestCase):
    setUp=SelectedTitleTests.setUp
    tearDown=SelectedTitleTests.tearDown
    settings=SelectedTitleTests.settings

    def response(self,method,path,body=None):
        import json,types
        from server import Handler
        from test_selected_exports_http import Connection
        data=json.dumps(body).encode() if body is not None else b''
        headers='Host: 127.0.0.1:8766\r\nOrigin: http://127.0.0.1:8766\r\nX-Repustar-Request: 1\r\nContent-Type: application/json\r\nContent-Length: '+str(len(data))+'\r\n'
        conn=Connection((method+' '+path+' HTTP/1.1\r\n'+headers+'\r\n').encode()+data)
        router=types.SimpleNamespace(dispatch=lambda handler,write:False)
        Handler(conn,('127.0.0.1',1),types.SimpleNamespace(server_port=8766,manager=types.SimpleNamespace(store=self.store),crm=router))
        head,payload=conn.output.getvalue().split(b'\r\n\r\n',1)
        return int(head.split()[1]),head.decode('ascii'),payload

    def test_unicode_filename_survives_both_handler_download_routes(self):
        from urllib.parse import unquote
        from test_selected_exports import A
        self.settings(A,ExportTitleTests().job()['settings'])
        before=self.store.saved()
        for fmt in ('xlsx','csv','json'):
            for method,path,body in [('GET','/api/jobs/'+A+'/export/'+fmt,None),
                    ('POST','/api/exports/selected',{'format':fmt,'selection':[{'job_id':A,'key':'only'}]})]:
                with self.subTest(method=method,format=fmt):
                    status,headers,payload=self.response(method,path,body)
                    self.assertEqual(status,200)
                    self.assertIn('Content-Disposition:',headers,'Download must have a Unicode-safe filename header')
                    disposition=next(line.split(': ',1)[1] for line in headers.splitlines() if line.startswith('Content-Disposition:'))
                    self.assertIn('filename="export.'+fmt+'"',disposition)
                    self.assertEqual(unquote(disposition.split("filename*=UTF-8''",1)[1]),
                                     'Москва — мебель — рейтинг до 3,9 — TG или WA.'+fmt)
                    self.assertTrue(payload)
        self.assertEqual(self.store.saved(),before)

    def test_header_helper_blocks_injection_and_quotes_reserved_characters(self):
        import export_titles
        helper=getattr(export_titles,'content_disposition',None)
        self.assertTrue(callable(helper),'Unicode Content-Disposition helper is required')
        value=helper('Москва \"x\"\r\nX-Evil: 1.csv')
        self.assertNotIn('\r',value);self.assertNotIn('\n',value)
        self.assertIn("filename*=UTF-8''",value)
        value.encode('ascii')


class CachedGoogleTitleTests(unittest.TestCase):
    setUp=SelectedTitleTests.setUp
    tearDown=SelectedTitleTests.tearDown
    settings=SelectedTitleTests.settings

    def test_cached_google_receipt_verifies_original_title_without_rename_or_recreate(self):
        import copy
        from unittest.mock import patch
        from google_export import GoogleExportService
        from test_selected_exports import A
        self.settings(A,ExportTitleTests().job()['settings'])
        calls=[];document={};legacy='РепуСтар · прежнее название'
        def transport(request):
            calls.append(request['action'])
            if request['action']=='create':
                document.update(copy.deepcopy(request['payload']));document['spreadsheetId']='TESTONLY_CACHED_SHEET_1234567890'
                return {'spreadsheetId':document['spreadsheetId']}
            return copy.deepcopy(document)
        with patch('google_export._title',return_value=legacy):
            first=GoogleExportService(self.store,transport=transport).export(A)
        second=GoogleExportService(self.store,transport=transport).export(A)
        self.assertEqual(first['title'],legacy);self.assertEqual(second['title'],legacy)
        self.assertTrue(second['cached']);self.assertTrue(second['verified'])
        self.assertEqual(calls,['create','read','read'])
