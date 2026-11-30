"""Offline category-unrestricted discovery and saved-intent contract."""
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import maps_reader as m
from search_checkpoint import settings_fingerprint

class OptionalNiches(unittest.TestCase):
    def test_empty_or_missing_selection_is_unrestricted(self):
        for extra in ({}, {'query':''}, {'query':'  '}, {'queries':[]}, {'query':'', 'queries':[]}):
            with self.subTest(extra=extra):
                s=m.validate_settings(dict(city='Москва',rating_max=3.7,phone_required=True)|extra)
                self.assertEqual(s['queries'],[])
                self.assertEqual(s['query'],'')
                self.assertEqual(m.validate_settings(s),s)
                self.assertEqual(s['rating_max'],3.7)
                self.assertTrue(s['phone_required'])
                self.assertEqual(m.effective_queries(s),[''])

    def test_reader_uses_one_unrestricted_organization_search(self):
        from urllib.parse import unquote
        calls=[]
        result=m.Reader(fetch=lambda url:(calls.append(url) or '[]'),sheets=lambda:set()).run(
            dict(city='Москва',queries=[],branches_enabled=False),lambda _:None,threading.Event())
        self.assertEqual(len(calls),1, 'Empty intent must not expand 100 catalog searches')
        self.assertEqual(len(set(calls)),1)
        self.assertIn('/search/организации Москва/',unquote(calls[0]))
        self.assertEqual({d['query_niche'] for d in result['summary']['discovery']},{''})

    def test_catalog_matches_frontend_and_is_not_user_selection(self):
        import subprocess
        frontend=json.loads(subprocess.check_output(['node','-e',"console.log(JSON.stringify(require('./web/simple-parser.js').nicheCatalog.map(n=>n.query)))"],cwd=Path(__file__).parent,text=True))
        from niche_catalog import CATALOG_QUERIES
        self.assertEqual(list(CATALOG_QUERIES),frontend)
        self.assertEqual(m.effective_queries(m.validate_settings({'city':'Москва'})),[''])
        with self.assertRaises(ValueError):m.validate_settings({'city':'Москва','queries':frontend})
        self.assertEqual(m.effective_queries(m.validate_settings({'city':'Москва','queries':[' A ','a','B']})),['A','B'])

    def test_unrestricted_fingerprint_is_independent_of_editorial_catalog(self):
        s=m.validate_settings({'city':'Москва'})
        explicit=m.validate_settings({'city':'Москва','query':'test'})
        before=settings_fingerprint(explicit)
        with patch('maps_reader.effective_queries',return_value=['changed']):
            self.assertEqual(settings_fingerprint(s),self._fingerprint_original(s))
            self.assertEqual(settings_fingerprint(explicit),before)

    @staticmethod
    def _fingerprint_original(s):
        from niche_catalog import CATALOG_QUERIES
        with patch('maps_reader.effective_queries',return_value=list(CATALOG_QUERIES)):
            return settings_fingerprint(s)

    def test_unrestricted_resume_keeps_intent_and_does_not_repeat_fetched_page(self):
        from test_maps_reader import row
        from search_checkpoint import validate_checkpoint
        event=threading.Event();calls=[]
        settings=dict(city='Москва',queries=[],limit=2,ranges_mode=True,until_target=True,finish_target=True,branches_enabled=False)
        def fetch(url):
            calls.append(url);event.set()
            return json.dumps([row(str(n))|{'fullAddress':'Москва, TESTONLY'} for n in (101,102)])
        first=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,event)
        self.assertEqual(first['status'],'cancelled');self.assertEqual(len(calls),1)
        event.clear()
        resumed=m.Reader(fetch=lambda u:self.fail('repeat '+u),sheets=lambda:set()).run(settings,lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
        self.assertEqual(resumed['status'],'completed');self.assertEqual(len(resumed['results']),2)
        self.assertEqual(m.validate_settings(settings)['queries'],[])
        with self.assertRaises(ValueError):validate_checkpoint(first['checkpoint'],m.validate_settings(settings|{'queries':['стоматология']}))

    def test_all_mode_retains_business_contact_filters_and_local_dedup(self):
        from test_maps_reader import row
        settings=dict(city='Москва',queries=[],limit=1,ranges_mode=True,until_target=True,finish_target=True,branches_enabled=False,rating_max=4,contact_filters_version=1,phone_required=True)
        candidates=[row(str(n))|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':4.9 if n==102 else 3.5,'reviewCount':20}} for n in (101,102,103,104)]
        candidates[2]['phones']=[]
        result=m.Reader(fetch=lambda _:json.dumps(candidates),sheets=lambda:set(),local_known=lambda:{'org:101'}).run(settings,lambda _:None,threading.Event())
        self.assertEqual([r['key'] for r in result['results']],['org:104'])

class UnrestrictedPipeline(unittest.TestCase):
    def test_harvest_accepts_unrelated_and_missing_categories_only_when_unrestricted(self):
        from test_network_seeds import branch
        for unrestricted in (True,False):
            with self.subTest(unrestricted=unrestricted):
                a=branch(101,5,chain={'id':'TESTONLY-A'},title='TESTONLY Alpha')
                b=branch(102,5,chain={'id':'TESTONLY-B'},title='TESTONLY Bravo')
                weak=branch(203,4,chain={'id':'TESTONLY-B'})|{'categories':[]}
                sibling=branch(204,5,chain={'id':'TESTONLY-B'})|{'categories':[{'name':'TESTONLY outside catalog'}]}
                calls=[]
                def fetch(url):
                    calls.append(url)
                    if len(calls)==1:return json.dumps([a,b])
                    if len(calls)==2:return json.dumps([a,weak,sibling])
                    raise m.p.Unavailable('TESTONLY bounded fixture exhausted')
                settings=dict(city='Москва',limit=1,branches_min=3,rating_max=4.2,until_target=True,smart_search=True)
                settings.update(queries=[] if unrestricted else ['цветы'])
                out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
                self.assertEqual([r['key'] for r in out['results']],['org:203'] if unrestricted else [])
                if unrestricted:self.assertEqual(len(calls),2)

    def test_generic_pagination_refinement_metrics_and_frontier_reuse(self):
        from datetime import datetime,timezone,timedelta
        from urllib.parse import unquote
        from test_maps_reader import row
        from frontier_reuse import plan_frontier
        s=m.validate_settings(dict(city='Москва',queries=[],limit=1,ranges_mode=True,until_target=True,finish_target=True,branches_enabled=False,site_enabled=False,rating_max=4))
        now=datetime.now(timezone.utc);calls=[]
        # Sparse metrics still require exact org-detail verification, regardless of category.
        sparse=row('501')|{'fullAddress':'Москва, TESTONLY улица, 1','categories':[],'ratingData':{}}
        def fetch(url):
            calls.append(url)
            if '/search/' in url:return json.dumps([sparse])+'<a href="?page=2">2</a>'
            return json.dumps([sparse|{'ratingData':{'ratingValue':3,'reviewCount':20}}])
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(s,lambda _:None,threading.Event())
        self.assertEqual([r['key'] for r in out['results']],['org:501'])
        self.assertEqual(out['results'][0]['rating_verification'],'verified')
        self.assertEqual(len(calls),2)
        cp=out['checkpoint'];urls=[unquote(x[0]) for x in cp['frontier']]
        self.assertTrue(any('/search/организации Москва TESTONLY улица/' in u for u in urls),urls)
        self.assertTrue(all(x[2]=='' for x in cp['frontier']))
        job=dict(id='a'*32,settings=s,status=out['status'],summary=out['summary'],results=out['results'],created_at=(now-timedelta(minutes=2)).isoformat(),finished_at=now.isoformat())
        warm,info=plan_frontier(s,[job],lambda _:cp,now=now)
        self.assertTrue(info['enabled'],info)
        self.assertEqual(len(warm['frontier']),2)
        self.assertTrue(warm['frontier'][0][0].endswith('?page=2'))
        self.assertTrue(all(x[2]=='' for x in warm['frontier']))
        new=m.Reader(fetch=lambda _:json.dumps([row('502')|{'categories':[],'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':3,'reviewCount':20}}]),sheets=lambda:set()).run(s,lambda _:None,threading.Event(),resume=warm)
        self.assertEqual([r['key'] for r in new['results']],['org:502'])

    def test_old_catalog_checkpoint_is_not_silently_reinterpreted(self):
        from niche_catalog import CATALOG_QUERIES
        from search_checkpoint import _digest,OPTIONAL,validate_checkpoint
        s=m.validate_settings(dict(city='Москва',queries=[],ranges_mode=True,until_target=True,finish_target=True))
        out=m.Reader(fetch=lambda _:'[]',sheets=lambda:set()).run(s,lambda _:None,threading.Event())
        cp=out['checkpoint']
        excluded=OPTIONAL|{'contact_filters_version','vk_required','message_match'}
        value={k:v for k,v in s.items() if k not in excluded}
        value['editorial_catalog']=list(CATALOG_QUERIES)
        cp['settingsfingerprint']=_digest(value)
        cp['checksum']=_digest({k:v for k,v in cp.items() if k!='checksum'})
        with self.assertRaises(ValueError):validate_checkpoint(cp,s)
        explicit=m.validate_settings(dict(city='Москва',query='цветы'))
        self.assertEqual(settings_fingerprint(explicit),_digest({k:v for k,v in explicit.items() if k not in excluded}))

if __name__=='__main__':unittest.main()
