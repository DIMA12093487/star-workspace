"""Isolated HTTP+SQLite regression; synthetic public card, no live requests."""
import unittest
import test_selected_contact_refresh as fixtures
from test_dgis_reader import synthetic_detail

class DgisSavedWebsiteRefreshTests(unittest.TestCase):
    setUp=fixtures.SelectedRefreshTests.setUp
    tearDown=fixtures.SelectedRefreshTests.tearDown
    request=fixtures.SelectedRefreshTests.request

    def test_production_detail_envelope_reaches_saved_card_not_html_validator(self):
        from unittest.mock import patch
        selected=dict(self.row,key='2gis:1',firm_id='1',source='2gis',maps_url='https://2gis.ru/moscow/firm/1',site=None)
        job=self.store.create(dict(kind='dgis',settings={'city':'Москва'}))
        self.store.update(job['id'],dict(status='completed',results=[selected]))
        original=self.store.get(job['id'])
        card=synthetic_detail(1).replace('</div></div>','</div><a href="https://marya.example/">marya.example</a></div>')
        calls=[]
        class Browser:
            def __init__(self,**kwargs):calls.append(('open',kwargs['profile_dir']))
            def get(self,url):
                calls.append(('detail',url))
                return dict(html=card,status=200,url=url,complete=True)
            def close(self):calls.append(('close',))
        class HTTP:
            def get(self,url):
                calls.append(('contact',url))
                if not url.startswith('https://marya.example/'):raise AssertionError('Detail leaked to contact HTTP')
                return '<html><a href="mailto:fresh@example.org">Email</a></html>'
        self.assertIsNone(self.manager.contact_refresh.fetch)
        with patch('dgis_transport.PublicBrowserTransport',Browser),patch('maps_reader.SafeHTTP',HTTP):
            code,op=self.request('/api/contact-refresh',dict(kind='dgis',keys=['2gis:1']))
            self.assertEqual(code,202);self.manager.contact_refresh.join()
        done=self.manager.contact_refresh.latest('dgis')
        self.assertEqual(done['status'],'completed',done)
        self.assertEqual(done['updated'],1)
        row=next(j['results'][0] for j in self.request('/api/jobs')[1] if j['id']==job['id'])
        self.assertEqual(row['site'],'https://marya.example/')
        self.assertIn('fresh@example.org',row['emails'])
        self.assertEqual(calls[0],('open',self.manager.dgis_profile_dir))
        self.assertEqual(calls[-1],('close',))
        self.assertEqual(self.store.get(job['id']),original)
        self.assertEqual(self.store.get(self.job['id']),self.original)

    def test_domain_website_reaches_saved_dgis_card_without_touching_other_sources(self):
        selected=dict(self.row,key='2gis:1',firm_id='1',source='2gis',maps_url='https://2gis.ru/moscow/firm/1',site=None)
        other=dict(selected,key='2gis:2',firm_id='2',maps_url='https://2gis.ru/moscow/firm/2')
        job=self.store.create(dict(kind='dgis',settings={'city':'Москва'}))
        self.store.update(job['id'],dict(status='completed',results=[selected,other],checkpoint={'TESTONLY':'original'}))
        original=self.store.get(job['id']);checkpoint=self.store.get_checkpoint(job['id'])
        card=synthetic_detail(1).replace('</div></div>','</div><a href="https://marya.example/">marya.example</a></div>')
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==selected['maps_url']:return card
            if url.startswith('https://marya.example/'):
                return '<html><a href="mailto:fresh@example.org">Email</a></html>'
            raise AssertionError('Unexpected synthetic request '+url)
        self.manager.contact_refresh.fetch=fetch
        code,op=self.request('/api/contact-refresh',dict(kind='dgis',keys=['2gis:1']))
        self.assertEqual(code,202)
        self.manager.contact_refresh.thread.join(10)
        done=self.manager.contact_refresh.latest('dgis')
        self.assertEqual(done['status'],'completed');self.assertEqual(done['processed'],1)
        self.assertEqual(done['updated'],1)
        rows=next(j['results'] for j in self.request('/api/jobs')[1] if j['id']==job['id'])
        self.assertEqual(rows[0]['site'],'https://marya.example/')
        self.assertIn('fresh@example.org',rows[0]['emails'])
        self.assertIn('old@example.org',rows[0]['emails'])
        self.assertEqual(rows[1],other)
        self.assertIn(selected['maps_url'],calls)
        self.assertIn('https://marya.example/',calls)
        self.assertEqual(self.store.get(job['id']),original)
        self.assertEqual(self.store.get_checkpoint(job['id']),checkpoint)
        self.assertEqual(self.store.get(self.job['id']),self.original)

if __name__=='__main__':unittest.main()
