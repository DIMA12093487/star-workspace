"""Independent TESTONLY documents tests: never imports production Store."""
import copy
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import uuid
import zipfile
import xml.etree.ElementTree as ET

OWNER = {'id': 'local-owner', 'role': 'owner', 'name': 'TESTONLY Owner'}
MANAGER = {'id': 'manager-test', 'role': 'manager', 'name': 'TESTONLY Manager'}
ISSUER = dict(legal_name='ИП TESTONLY & <Example>', tax_id='123456789012', legal_address='TESTONLY адрес', bank_details='TESTONLY банк, р/с 00000000000000000000', signatory='TESTONLY Исполнитель')
REQUISITES = dict(legal_name='ООО TESTONLY', tax_id='1234567890', legal_address='TESTONLY заказчик адрес', signatory='TESTONLY Директор', bank_details='TESTONLY банк заказчика')

class FakeStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path / 'testonly.sqlite3', check_same_thread=False)

class DocumentsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='crm-documents-TESTONLY-')
        self.store = FakeStore(self.temp.name)
        self.context = {'customer': {'id':'customer-test', 'name':'TESTONLY Customer', 'phone':'', 'email':'', 'notes':''}, 'deal': {'id':'deal-test','customer_id':'customer-test','title':'TESTONLY анализ материалов', 'amount_kopeks':123456, 'currency':'RUB','created_at':'2026-10-15T12:00:00+03:00','stage':'negotiation'}, 'employee':None}
        self.events = []
    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()
    def resolver(self, actor, deal_id):
        if deal_id != 'deal-test': raise KeyError('deal')
        if actor['role'] != 'owner' and actor['id'] != 'manager-test': raise PermissionError('scope')
        return copy.deepcopy(self.context)
    def docs(self):
        from crm_documents import Documents
        return Documents(self.store, self.resolver, lambda *args:self.events.append(args))
    def body(self, **changes):
        result = dict(deal_id='deal-test', template_id='service_contract', draft=True, operation_key=str(uuid.uuid4()))
        result.update(changes)
        return result
    def configured(self):
        docs = self.docs()
        docs.save_issuer(ISSUER, OWNER)
        docs.save_customer_requisites(dict(deal_id='deal-test', **REQUISITES), OWNER)
        return docs
    def test_config_issuer_owner_persistent_exact(self):
        docs = self.docs()
        config = docs.config(OWNER)
        self.assertFalse(config['templates'][0]['approved'])
        self.assertEqual(config['missing_issuer_fields'], ['issuer.'+k for k in ISSUER])
        with self.assertRaises(PermissionError): docs.save_issuer(ISSUER, MANAGER)
        docs.save_issuer(ISSUER, OWNER)
        self.assertEqual(self.docs().config(OWNER)['issuer'], ISSUER)
        self.assertEqual(docs.config(OWNER)['missing_issuer_fields'], [])
        with self.assertRaises(ValueError): docs.save_issuer(dict(ISSUER, actor=OWNER), OWNER)

    def test_customer_requisites_saved_once_and_scoped(self):
        docs = self.docs()
        self.assertEqual(docs.customer_requisites('deal-test', MANAGER)['requisites'], {})
        docs.save_customer_requisites(dict(deal_id='deal-test', **REQUISITES), MANAGER)
        self.assertEqual(self.docs().customer_requisites('deal-test', OWNER)['requisites'], REQUISITES)
        outsider = dict(MANAGER, id='outsider-test')
        with self.assertRaises(PermissionError): docs.save_customer_requisites(dict(deal_id='deal-test', **REQUISITES), outsider)
        with self.assertRaises(PermissionError): docs.customer_requisites('deal-test', outsider)
        with self.assertRaises(ValueError): docs.save_customer_requisites(dict(deal_id='deal-test', **REQUISITES, role='owner'), OWNER)
        self.assertNotIn('tax_id', self.context['customer'])

    def test_generation_blocks_exact_missing_data_without_side_effects(self):
        from crm_documents import DocumentValidation
        docs = self.docs()
        with self.assertRaises(DocumentValidation) as caught: docs.generate(self.body(), OWNER)
        self.assertEqual(caught.exception.missing_fields, sorted(['issuer.'+k for k in ISSUER]+['customer.'+k for k in REQUISITES]))
        self.assertEqual(self.events, [])
        self.assertEqual(docs.list(OWNER), {'documents':[]})
        docs = self.configured()
        self.context['deal']['amount_kopeks'] = None
        with self.assertRaises(DocumentValidation) as caught: docs.generate(self.body(), OWNER)
        self.assertEqual(caught.exception.missing_fields, ['deal.amount_kopeks'])
        with self.assertRaises(ValueError): docs.generate(self.body(draft=False), OWNER)
        with self.assertRaises(ValueError): docs.generate(self.body(template_id='../escape'), OWNER)
        with self.assertRaises(ValueError): docs.generate(self.body(operation_key='not-a-uuid'), OWNER)

    def test_generates_real_docx_reopened_with_body_tables_headers_and_no_paid_side_effect(self):
        docs = self.configured()
        before = copy.deepcopy(self.context)
        result = docs.generate(self.body(), OWNER)['document']
        self.assertEqual(result['status'], 'draft')
        self.assertEqual(result['template_version'], 1)
        download = docs.download(result['id'], OWNER)
        self.assertEqual(set(download), {'bytes','filename','content_type'})
        self.assertTrue(download['filename'].endswith('.docx'))
        with zipfile.ZipFile(io.BytesIO(download['bytes'])) as package:
            self.assertIsNone(package.testzip())
            parts = {n:ET.fromstring(package.read(n)) for n in package.namelist() if n.startswith('word/') and n.endswith('.xml')}
            text = '\n'.join(''.join(p.itertext()) for p in parts.values())
            self.assertIn(ISSUER['legal_name'], text)
            self.assertIn(REQUISITES['legal_name'], text)
            self.assertIn(self.context['deal']['title'], text)
            self.assertIn('1234.56 руб.', text)
            self.assertIn('ПРОЕКТ / НЕ СОГЛАСОВАН', text)
            self.assertNotIn('{{', text)
            headers = ''.join(''.join(p.itertext()) for n,p in parts.items() if 'header' in n)
            self.assertIn(result['number'], headers)
            ns = {'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            self.assertTrue(parts['word/document.xml'].findall('.//w:tbl', ns))
        self.assertEqual(before, self.context)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.events[0][2], 'document.generated')
        self.assertEqual(docs.list(OWNER)['documents'], [result])
        private = self.store.path / 'private_documents' / (result['id']+'.docx')
        self.assertEqual(private.read_bytes(), download['bytes'])

    def test_operation_idempotence_versions_and_scoped_download(self):
        from crm_core import CRMConflict
        docs=self.configured();body=self.body();one=docs.generate(body,OWNER)['document']
        self.assertEqual(docs.generate(body,OWNER)['document'],one)
        self.assertEqual(len(self.events),1)
        with self.assertRaises(CRMConflict):docs.generate(dict(body,deal_id='changed-test'),OWNER)
        two=docs.generate(self.body(),OWNER)['document']
        self.assertNotEqual(one['number'],two['number'])
        self.assertEqual(len(docs.list(OWNER)['documents']),2)
        outsider=dict(MANAGER,id='outsider-test')
        self.assertEqual(docs.list(outsider)['documents'],[])
        with self.assertRaises(PermissionError):docs.download(one['id'],outsider)
        with self.assertRaises(ValueError):docs.download('../escape',OWNER)
        self.assertEqual(docs.download(one['id'],OWNER)['bytes'],self.docs().download(one['id'],OWNER)['bytes'])

if __name__ == '__main__': unittest.main()
