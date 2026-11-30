"""Offline export contract tests; synthetic fixtures only."""
import copy
import csv
import importlib.util
import io
import json
from pathlib import Path
import unittest
import zipfile
import xml.etree.ElementTree as ET

from openpyxl import load_workbook


class ExportTests(unittest.TestCase):
    def export(self, job, fmt):
        self.assertIsNotNone(importlib.util.find_spec('exports'), 'exports module must exist')
        from exports import export_job
        return export_job(job, fmt)

    def job(self):
        return {'id': 'a' * 32, 'status': 'completed', 'created_at': '2026-10-21T10:00:00Z',
                'settings': {'city': 'Казань', 'query': 'кофейня'},
                'results': [{'key': 'org:1', 'name': '=1+1', 'category': 'Кофе & чай',
                             'city': 'Казань', 'address': 'ул. «Мира»; 1\nэтаж 2',
                             'phones': ['+79990000000'], 'emails': [], 'site': None,
                             'rating': 0, 'reviews': 0, 'telegram': ['https://t.me/example'],
                             'whatsapp': [], 'vk': [], 'maps_url': 'https://yandex.ru/maps/org/1',
                             'evidence': [{'kind': 'public_maps_ssr', 'url': 'https://example.org/?a=1&b=2',
                                           'checked_at': '2026-10-21T09:59:00Z'}]}],
                'summary': {'accepted': 1, 'rejected_samples': [{'name': 'EXCLUDED'}]},
                'progress': {'accepted': 1}, 'errors': []}

    def test_json_preserves_saved_values_without_request_or_rejected_data(self):
        job = self.job()
        original = copy.deepcopy(job)
        job['api_token'] = 'TOPSECRET'
        job['request'] = {'arbitrary': 'HTTPSECRET'}
        job['settings']['password'] = 'SETTINGSSECRET'
        data, content_type, filename = self.export(job, 'json')
        saved = json.loads(data)
        self.assertEqual(saved['results'], original['results'])
        self.assertEqual(saved['settings'], original['settings'])
        self.assertEqual(saved['id'], job['id'])
        self.assertEqual(saved['progress'], job['progress'])
        self.assertEqual(saved['status'], 'completed')
        for secret in ('TOPSECRET', 'HTTPSECRET', 'SETTINGSSECRET', 'EXCLUDED'):
            self.assertNotIn(secret, data.decode('utf-8'))
        self.assertEqual(content_type, 'application/json; charset=utf-8')
        self.assertEqual(filename, 'Казань — кофейня.json')
        self.assertEqual(job['results'], original['results'])

    def test_xlsx_roundtrip_text_numeric_styles_and_xml(self):
        job = self.job()
        job['results'].append({'name': 'Ёж 🦔 <&> "кафе"', 'rating': None, 'reviews': None})
        data, content_type, filename = self.export(job, 'xlsx')
        self.assertEqual(content_type, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertTrue(filename.endswith('.xlsx'))
        ws = load_workbook(io.BytesIO(data), data_only=False).active
        self.assertEqual(ws.max_column, 14)
        self.assertEqual(ws['A2'].value, '=1+1')
        self.assertEqual(ws['A2'].data_type, 's')
        self.assertEqual(ws['E2'].value, '+79990000000')
        self.assertEqual(ws['E2'].data_type, 's')
        self.assertEqual(ws['E2'].number_format, '@')
        self.assertEqual(ws['H2'].value, 0)
        self.assertEqual(ws['I2'].value, 0)
        self.assertEqual(ws['H2'].data_type, 'n')
        self.assertEqual(ws['I2'].data_type, 'n')
        self.assertIsNone(ws['H3'].value)
        self.assertIsNone(ws['I3'].value)
        self.assertEqual(ws['A3'].value, 'Ёж 🦔 <&> "кафе"')
        self.assertEqual(ws['D2'].value, job['results'][0]['address'])
        self.assertEqual(ws['N2'].value, '2026-10-21T09:59:00Z')
        self.assertEqual(ws.freeze_panes, 'A2')
        self.assertEqual(ws.auto_filter.ref, 'A1:N3')
        self.assertTrue(ws['A1'].font.bold)
        self.assertGreater(ws.column_dimensions['D'].width, 20)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            for name in archive.namelist():
                if name.endswith('.xml'):
                    ET.fromstring(archive.read(name))
            root = ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
            self.assertEqual(root.findall('.//s:f', ns), [])
            self.assertEqual(root.find('.//s:c[@r="A2"]', ns).get('t'), 'inlineStr')

    def test_csv_bom_semicolon_formula_and_phone_protection(self):
        job = self.job()
        for value in ('+SUM(1)', '-SUM(1)', '@SUM(1)', ' \t=1+1', '\r=1', '\n=2'):
            job['results'].append({'name': value})
        data, content_type, filename = self.export(job, 'csv')
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(content_type, 'text/csv; charset=utf-8')
        self.assertTrue(filename.endswith('.csv'))
        rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(len(rows[0]), 14)
        self.assertEqual(rows[1][0], "'=1+1")
        self.assertEqual(rows[1][4], "'+79990000000")
        self.assertEqual(rows[1][3], job['results'][0]['address'])
        self.assertEqual(rows[1][7:9], ['0', '0'])
        for row in rows[2:]:
            self.assertTrue(row[0].startswith("'"))

    def test_empty_results_and_strict_input_validation(self):
        for fmt in ('xlsx', 'csv', 'json'):
            data, _, filename = self.export({'id': 'job-1_2', 'results': []}, fmt)
            self.assertEqual(filename, 'parser_job-1_2.' + fmt)
            if fmt == 'xlsx':
                ws = load_workbook(io.BytesIO(data)).active
                self.assertEqual(ws.max_row, 1)
                self.assertEqual(ws.auto_filter.ref, 'A1:N1')
            elif fmt == 'csv':
                self.assertEqual(len(list(csv.reader(io.StringIO(data.decode('utf-8-sig')), delimiter=';'))), 1)
            else:
                self.assertEqual(json.loads(data)['results'], [])
        for fmt in ('XLSX', '.csv', 'csv ', 'xml', '', None, ['csv']):
            with self.subTest(fmt=fmt), self.assertRaises(ValueError):
                self.export(self.job(), fmt)
        for ident in ('../x', 'x\r\nHeader', '/tmp/x', '', None, 'я', 'a' * 65):
            with self.subTest(id=ident), self.assertRaises(ValueError):
                self.export({'id': ident, 'results': []}, 'json')
        with self.assertRaises(ValueError):
            self.export({'id': 'ok', 'results': {}}, 'json')

    def test_unknown_nested_fields_and_explicitly_excluded_records_never_export(self):
        job = self.job()
        job['results'][0]['api_token'] = 'SECRETROW'
        job['results'][0]['evidence'][0]['request'] = {'token': 'SECRETEVIDENCE'}
        job['results'][0]['branch_evidence'] = [{'org_id': '2', 'rating': None, 'checked_at': None,
                                                'cookie': 'SECRETBRANCH'}]
        job['results'].append({'name': 'EXCLUDEDSAVED', 'excluded': True})
        original = copy.deepcopy(job)
        for fmt in ('json', 'csv', 'xlsx'):
            data, _, _ = self.export(job, fmt)
            if fmt == 'xlsx':
                ws = load_workbook(io.BytesIO(data)).active
                text = str(list(ws.values))
                self.assertEqual(ws.max_row, 2)
            else:
                text = data.decode('utf-8-sig')
            for secret in ('SECRETROW', 'SECRETEVIDENCE', 'SECRETBRANCH', 'EXCLUDEDSAVED'):
                self.assertNotIn(secret, text)
        self.assertEqual(job, original)
        saved = json.loads(self.export(job, 'json')[0])
        self.assertEqual(saved['results'][0]['branch_evidence'],
                         [{'org_id': '2', 'rating': None, 'checked_at': None}])


class ExportHTTPTests(unittest.TestCase):
    def test_real_http_exports_saved_results_and_rejects_unlisted_paths(self):
        import tempfile, threading
        from http.client import HTTPConnection
        import server
        with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
            store = server.Store(tmp)
            manager = server.Manager(store)
            http = server.make_server(manager, 0)
            thread = threading.Thread(target=http.serve_forever); thread.start()
            try:
                job = store.create({'kind': 'maps', 'settings': {'query': 'TESTONLY', 'city': 'Москва'}})
                store.update(job['id'], {'status': 'completed', 'results': ExportTests().job()['results']})
                before = store.get(job['id'])
                def get(path):
                    conn = HTTPConnection('127.0.0.1', http.server_port, timeout=5)
                    try:
                        conn.request('GET', path)
                        reply = conn.getresponse()
                        return reply.status, dict(reply.getheaders()), reply.read()
                    finally:
                        conn.close()
                for fmt in ('xlsx', 'csv', 'json'):
                    status, headers, data = get('/api/jobs/' + job['id'] + '/export/' + fmt)
                    self.assertEqual(status, 200)
                    self.assertIn('attachment;', headers['Content-Disposition'])
                    from urllib.parse import unquote
                    self.assertEqual(unquote(headers['Content-Disposition'].split("filename*=UTF-8''",1)[1]), 'Москва — TESTONLY.' + fmt)
                    if fmt == 'xlsx':
                        self.assertEqual(load_workbook(io.BytesIO(data)).active.max_row, 2)
                    elif fmt == 'csv':
                        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
                    else:
                        self.assertEqual(len(json.loads(data)['results']), 1)
                self.assertEqual(get('/api/jobs/' + job['id'] + '/export/exe')[0], 404)
                self.assertEqual(get('/api/jobs/' + job['id'] + '/export/csv?path=evil')[0], 404)
                self.assertEqual(store.get(job['id']), before)
                self.assertEqual(store.leads(), [])
            finally:
                http.shutdown(); http.server_close(); thread.join(3)
                manager.close(); store.close()


if __name__ == '__main__':
    unittest.main()
