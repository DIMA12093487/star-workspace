"""TESTONLY coverage fixtures; no real network or runtime writes."""
import json
import threading
import unittest
from unittest.mock import patch
from urllib.parse import unquote
import maps_reader as m
from test_maps_reader import row

BASE = dict(query='салон связи', city='Москва', limit=20)

class CoverageTests(unittest.TestCase):
    def run_pages(self, pages, settings=None, **kwargs):
        calls=[]
        def fetch(url):
            calls.append(url)
            value=pages[len(calls)-1]
            if isinstance(value,Exception): raise value
            return value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
        result=m.Reader(fetch=fetch,sheets=lambda:set(),**kwargs).run(BASE|(settings or {}),lambda v:None,threading.Event())
        return result,calls

    def test_geo_refined_pass_discovers_new_org_and_keeps_original_provenance(self):
        a=row('101')|{'fullAddress':'Россия, Москва, Первая улица, 1'}
        b=row('102')|{'fullAddress':'Россия, Москва, Вторая улица, 2'}
        with patch.object(m.p,'stamp',side_effect=(lambda: 'TESTONLY-observed')):
            result,calls=self.run_pages([[a],[a,b]],{'discovery_passes':2})
        self.assertEqual(len(calls),2)
        self.assertEqual([c['key'] for c in result['results']],['org:101','org:102'])
        self.assertEqual(result['progress']['candidates'],2)
        self.assertEqual(result['progress']['rejected'],0)
        self.assertEqual(unquote(calls[1]),'https://yandex.ru/maps/213/moscow/search/салон связи Москва Первая улица/')
        self.assertEqual(result['results'][0]['evidence'][0]['url'],calls[0])
        self.assertEqual(result['results'][1]['evidence'][0]['url'],calls[1])
        coverage=result['summary']['discovery']
        self.assertEqual(len(coverage),2)
        self.assertEqual(coverage[1]['seed']['source_url'],calls[0])
        self.assertEqual(coverage[1]['seed']['address'],a['fullAddress'])
        self.assertEqual(coverage[1]['new_candidates'],1)
        self.assertNotEqual(result['status'],'completed')

    def test_later_pass_reuses_chain_read_and_preserves_each_observation_time(self):
        a=row('101',chain={'id':'TESTONLY-chain'})|{'fullAddress':'Россия, Москва, Первая улица, 1'}
        b=row('102',chain={'id':'TESTONLY-chain'})|{'fullAddress':'Россия, Москва, Вторая улица, 2'}
        c=row('103',chain={'id':'TESTONLY-chain'})|{'fullAddress':'Россия, Москва, Третья улица, 3'}
        stamps=iter('TESTONLY-time-'+str(i) for i in range(100))
        with patch.object(m.p,'stamp',side_effect=lambda:next(stamps)):
            result,calls=self.run_pages([[a],[c],[a,b]],{'discovery_passes':2,'branches_min':3})
        self.assertEqual(len(calls),3)
        self.assertEqual(len(result['results']),1)
        accepted=result['results'][0]
        self.assertEqual(accepted['key'],'org:102')
        self.assertEqual(accepted['evidence'][0]['checked_at'],result['summary']['discovery'][1]['checked_at'])
        proof={v['org_id']:v for v in accepted['branch_evidence']}
        self.assertEqual(proof['101']['source_url'],calls[0])
        self.assertEqual(proof['101']['checked_at'],result['summary']['discovery'][0]['checked_at'])
        self.assertEqual(proof['102']['checked_at'],result['summary']['discovery'][1]['checked_at'])
        self.assertEqual(proof['103']['source_url'],calls[1])
        self.assertEqual(result['progress']['candidates'],2)

    def test_repeated_and_failed_passes_do_not_inflate_or_loop(self):
        a=row('101')|{'fullAddress':'Россия, Москва, Первая улица, 1'}
        b=row('102')|{'fullAddress':'Россия, Москва, Вторая улица, 2'}
        result,calls=self.run_pages([[a],[b],[b]],{'discovery_passes':3})
        self.assertEqual(result['progress']['candidates'],2)
        self.assertEqual(len(calls),3)
        self.assertEqual(result['summary']['discovery'][2]['status'],'repeated_page')
        self.assertEqual([c['key'] for c in result['results']],['org:101','org:102'])
        result,calls=self.run_pages([[a],m.p.Blocked('TESTONLY blocked'),[a]],{'discovery_passes':3})
        self.assertEqual(len(calls),2)
        # Existing transport contract distinguishes a true global source block
        # from ordinary unavailable HTTP; verified against the pre-edit Reader.
        self.assertEqual(result['summary']['discovery'][1]['status'],'blocked')
        self.assertEqual([c['key'] for c in result['results']],['org:101'])
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['summary']['reason'],'source_unavailable')
        self.assertTrue(result['errors'],'global block must remain an explicit error')

    def test_shared_budget_and_cancel_stop_later_passes(self):
        a=row('101')|{'fullAddress':'Россия, Москва, Первая улица, 1'}
        for mode in ('deadline','cancelled'):
            with self.subTest(mode=mode):
                event=threading.Event(); state=dict(t=0.0); calls=[]
                def fetch(url):
                    calls.append(url)
                    if len(calls)==1: return json.dumps([a],ensure_ascii=False)
                    if mode=='cancelled': event.set()
                    else: state['t']=10.0
                    return json.dumps([a],ensure_ascii=False)
                result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:state['t']).run(BASE|{'discovery_passes':3,'budget_seconds':10},lambda v:None,event)
                self.assertEqual(result['summary']['reason'],mode)
                self.assertEqual(len(calls),2)
                self.assertEqual([c['key'] for c in result['results']],['org:101'])

    def test_zero_results_passes_seed_nothing_and_never_shrink_filters(self):
        result,calls=self.run_pages([{"total":0}],{'discovery_passes':4,'rating_max':4.2,'branches_min':4})
        self.assertEqual(len(calls),1)
        self.assertEqual(result['results'],[])
        self.assertEqual((result['status'],result['summary']['reason']),('partial','source_exhausted'))
        self.assertEqual(len(result['summary']['discovery']),1)
        self.assertEqual(result['summary']['discovery'][0]['new_candidates'],0)
        self.assertEqual(result['summary']['discovery'][0]['observed'],0)
        self.assertFalse(result['errors'])

    def test_contacts_enriched_once_per_org_across_passes(self):
        a=row('101',url='https://testonly.example/')|{'fullAddress':'Россия, Москва, Первая улица, 1'}
        pages=[json.dumps([a],ensure_ascii=False),'<html>TESTONLY contacts</html>',json.dumps([a],ensure_ascii=False)]
        calls=[]
        def fetch(url):
            calls.append(url)
            if url.startswith('https://yandex.ru/'): return pages[0] if calls.count(url)==1 else pages[2]
            return pages[1]
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'discovery_passes':2},lambda v:None,threading.Event())
        self.assertEqual(len([u for u in calls if not u.startswith('https://yandex.ru/')]),1)
        self.assertEqual(len(result['results']),1)
        self.assertEqual(result['results'][0]['phones'],['+79991234567'])

    def test_pass_setting_is_strict_bounded_and_opt_in(self):
        self.assertEqual(m.validate_settings(BASE)['discovery_passes'],1)
        for bad in (True,None,'2',2.0,0,7):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                m.validate_settings(BASE|{'discovery_passes':bad})
        self.assertEqual(m.validate_settings(BASE|{'discovery_passes':6})['discovery_passes'],6)
        result,calls=self.run_pages([[row()]])
        self.assertEqual(len(calls),1)
