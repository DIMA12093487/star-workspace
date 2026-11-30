"""TESTONLY agency fixtures; no production writes or network."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

BASE = dict(query='кофейня', city='Москва', limit=3)

class AgencySettingsTests(unittest.TestCase):
    def test_strict_bounds_defaults_and_conflicts(self):
        s = m.validate_settings(BASE)
        self.assertEqual((s['rating_max'], s['branches_min']), (5, 1))
        for key, values in {'rating_max': [True, None, '4.2', -0.01, 5.01, float('nan'), float('inf'), -float('inf')], 'branches_min': [True, None, '4', 4.0, 0, 10001]}.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    m.validate_settings(BASE | {key: value})
        for changes in ({'rating_min':4.3,'rating_max':4.2}, {'hide_networks':True,'branches_min':4}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                m.validate_settings(BASE | changes)
        for changes in ({'rating_min':0,'rating_max':0,'branches_min':1}, {'rating_min':5,'rating_max':5,'branches_min':10000}):
            self.assertEqual(m.validate_settings(BASE | changes) | changes, m.validate_settings(BASE | changes))

    def test_huge_numeric_rating_bounds_raise_validation_error_not_overflow(self):
        for key in ('rating_min','rating_max'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.validate_settings(BASE|{key:10**1000})

class AgencyReaderTests(unittest.TestCase):
    def run_rows(self, discovery, network=None, settings=None, **kwargs):
        calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps(discovery if len(calls)==1 else network, ensure_ascii=False)
        result=m.Reader(fetch=fetch, sheets=lambda:set(), **kwargs).run(BASE | (settings or {}), lambda x:None, threading.Event())
        return result,calls

    def test_upper_bound_exact_precision_unknown_and_legacy_defaults(self):
        rows=[row(str(101+i)) | {'ratingData':rd} for i,rd in enumerate([
            {'ratingValue':4.2}, {'ratingValue':4.20000001}, {}, {'ratingValue':0}, {'ratingValue':float('nan')}, {'ratingValue':5}])]
        result,calls=self.run_rows(rows,settings={'rating_max':4.2,'limit':100})
        self.assertEqual([c['key'] for c in result['results']], ['org:101','org:104'])
        self.assertEqual(len(calls),1)
        legacy,calls=self.run_rows(rows,settings={'limit':100})
        self.assertEqual(len(legacy['results']),6)
        self.assertEqual(len(calls),1)
        zero,_=self.run_rows(rows,settings={'rating_max':0})
        self.assertEqual([c['rating'] for c in zero['results']],[0])

    def test_verified_network_unique_active_city_addresses_with_provenance(self):
        selected=row(chain={'id':'TESTONLY-chain','quantityInCity':900},branch_count=999) | {'ratingData':{'ratingValue':4.2}}
        good=[row(str(200+i),chain={'id':'TESTONLY-chain'}) | {'fullAddress':f'Россия, Москва, Тестовая, {i+2}'} for i in range(3)]
        noise=[good[0] | {'id':'300'}, row('301',chain={'id':'other'}), row('302',chain={'id':'TESTONLY-chain'}) | {'fullAddress':'Россия, Московская область, Химки, 1'}, row('303',chain={'id':'TESTONLY-chain'}) | {'status':'closed'}, row('304',chain={'id':'TESTONLY-chain'},isAdvertisement=True)]
        result,calls=self.run_rows([selected],good+noise,{'branches_min':4,'rating_max':4.2})
        self.assertEqual(len(calls),2)
        c=result['results'][0]
        self.assertEqual((c['branches_min'],c['branches_exact'],c['branch_scope']),(4,False,'city'))
        self.assertEqual(c['rating'],4.2)
        self.assertEqual(len(c['branch_evidence']),4)
        self.assertEqual({b['org_id'] for b in c['branch_evidence']},{'101','201','202','300'})
        self.assertTrue(all(b['chain_id']=='TESTONLY-chain' and b['address'] and b['maps_url'] and b['source_url'] in calls for b in c['branch_evidence']))
        self.assertTrue(any(e['kind']=='chain_matching_unique_addresses_minimum' and e['url']==calls[1] for e in c['evidence']))
        self.assertIn('Рейтинг относится к выбранной слабой точке',c['notes'])
        insufficient,calls=self.run_rows([selected],good[:2]+noise,{'branches_min':4,'rating_max':4.2})
        self.assertEqual(insufficient['results'],[])
        fake,calls=self.run_rows([row(branch_count=999)],good,{'branches_min':4})
        self.assertEqual(fake['results'],[]); self.assertEqual(len(calls),1)

    def test_chain_cache_one_result_per_chain_and_no_generic_collapse(self):
        rows=[row(str(101+i),chain={'id':'TESTONLY-chain'}) | {'fullAddress':f'Россия, Москва, Тестовая, {i+1}'} for i in range(3)]
        result,calls=self.run_rows(rows,rows,{'branches_min':3})
        self.assertEqual(len(result['results']),1); self.assertEqual(len(calls),2)
        # A rejected chain is verified once, even if discovery has multiple cards.
        result,calls=self.run_rows(rows,[],{'branches_min':4})
        self.assertEqual(result['results'],[]); self.assertEqual(len(calls),2)
        generic,calls=self.run_rows(rows)
        self.assertEqual(len(generic['results']),3); self.assertEqual(len(calls),1)
        self.assertNotIn('branches_min',generic['results'][0])

    def test_failed_chain_cached_and_other_chain_can_succeed(self):
        rows=[row(str(101+i),chain={'id':chain}) | {'title':name} for i,(chain,name) in enumerate([('bad','TESTONLY bad'),('bad','TESTONLY alias'),('good','TESTONLY good')])]
        calls=[]
        def fetch(url):
            calls.append(url)
            if len(calls)==1: return json.dumps(rows)
            if len(calls)==2: raise m.p.Unavailable('TESTONLY network unavailable')
            return json.dumps([row('201',chain={'id':'good'}) | {'fullAddress':'Россия, Москва, Вторая, 2'}])
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'branches_min':2},lambda x:None,threading.Event())
        self.assertEqual([r['key'] for r in result['results']],['org:103'])
        self.assertEqual(len(calls),3)
        self.assertTrue(any('сети' in v for v in result['summary']['limitations']))

    def test_unrelated_brand_page_cannot_verify_discovery_claims(self):
        rows=[row(str(101+i),chain={'id':'TESTONLY-chain'}) | {'fullAddress':f'Россия, Москва, Тестовая, {i+1}'} for i in range(4)]
        unrelated=[row('501',chain={'id':'other'})]
        result,calls=self.run_rows(rows,unrelated,{'branches_min':4})
        self.assertEqual(result['results'],[])
        self.assertEqual(len(calls),2)

    def test_branch_evidence_has_observation_timestamp_and_selected_rating_scope(self):
        a=row(chain={'id':'TESTONLY-chain'})
        b=row('202',chain={'id':'TESTONLY-chain'})|{'fullAddress':'Россия, Москва, Вторая, 2'}
        result,calls=self.run_rows([a],[b],{'branches_min':2})
        c=result['results'][0]
        self.assertEqual(c['rating_scope'],'selected_branch')
        self.assertTrue(all(b['checked_at'] for b in c['branch_evidence']))

    def test_cancel_or_deadline_during_failed_chain_fetch_wins(self):
        for mode in ('cancelled','deadline'):
            with self.subTest(mode=mode):
                event=threading.Event(); clock=[0]; calls=[]
                def fetch(url):
                    calls.append(url)
                    if len(calls)==1: return json.dumps([row(chain={'id':'TESTONLY-chain'})])
                    if mode=='cancelled': event.set()
                    else: clock[0]=10
                    raise m.p.Unavailable('TESTONLY failed chain fetch')
                result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:clock[0]).run(BASE|{'branches_min':4,'budget_seconds':10},lambda x:None,event)
                self.assertEqual(result['summary']['reason'],mode)
                self.assertEqual(result['results'],[]); self.assertEqual(len(calls),2)

    def test_authoritative_and_staged_dedup_precede_network(self):
        rows=[row('101',chain={'id':'TESTONLY-chain'})|{'title':'TESTONLY known name'},row('102',chain={'id':'TESTONLY-chain'},url='https://testonly.example/'),row('103',chain={'id':'TESTONLY-chain'})]
        calls=[]
        result=m.Reader(fetch=lambda u:(calls.append(u) or json.dumps(rows)),sheets=lambda:{'name:'+m.p.norm('TESTONLY known name'),'site:testonly.example'},local_known=lambda:{'org:103'}).run(BASE|{'branches_min':4},lambda x:None,threading.Event())
        self.assertEqual(result['results'],[]); self.assertEqual(len(calls),1)
        calls.clear()
        def fail(): raise m.p.Unavailable('TESTONLY authority unavailable')
        result=m.Reader(fetch=lambda u:calls.append(u),sheets=fail).run(BASE|{'branches_min':4},lambda x:None,threading.Event())
        self.assertEqual(result['status'],'failed'); self.assertEqual(calls,[])

    def test_same_public_source_not_retried_after_failure(self):
        rows=[row('101',url='https://testonly.example/'),row('102',url='https://testonly.example/')]
        calls=[]
        def fetch(url):
            calls.append(url)
            if len(calls)==1: return json.dumps(rows)
            raise m.p.Unavailable('TESTONLY website unavailable')
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE,lambda x:None,threading.Event())
        self.assertEqual(len(result['results']),2)
        self.assertEqual(len(calls),2)

    def test_malformed_public_chain_ids_never_prove_a_network(self):
        for chain in ('fake', {'id':True}, {'id':['fake']}, {'id':{'fake':'id'}}, {'id':'   '}):
            with self.subTest(chain=chain):
                rows=[row(str(101+i),chain=chain)|{'fullAddress':f'Россия, Москва, Тестовая, {i+1}'} for i in range(4)]
                result,calls=self.run_rows(rows,rows,{'branches_min':4})
                self.assertEqual(result['results'],[])
                self.assertEqual(len(calls),1)

    def test_same_org_with_differing_source_addresses_is_not_two_branches(self):
        selected=row(chain={'id':'TESTONLY-chain'})
        moved=selected|{'fullAddress':'Россия, Москва, Переехавшая, 2'}
        result,calls=self.run_rows([selected],[moved],{'branches_min':2})
        self.assertEqual(result['results'],[])
        self.assertEqual(len(calls),2)

import test_server as server_tests

class AgencyHTTPTests(unittest.TestCase):
    setUp=server_tests.HTTPTests.setUp
    stop=server_tests.HTTPTests.stop
    request=server_tests.HTTPTests.request

    def test_extended_settings_and_provenance_survive_http_persistence_import(self):
        rows=[row(str(101+i),chain={'id':'TESTONLY-chain'})|{'ratingData':{'ratingValue':4.2},'fullAddress':f'Россия, Москва, Тестовая, {i+1}'} for i in range(4)]
        self.manager.reader_factory=lambda path:m.Reader(sheets=lambda:set(),fetch=lambda u:json.dumps(rows))
        body={'kind':'maps','settings':BASE|{'rating_max':4.2,'branches_min':4}}
        status,j,_=self.request('/api/jobs','POST',body)
        self.assertEqual(status,201); self.manager.join()
        _,saved,_=self.request('/api/jobs/'+j['id'])
        self.assertEqual(saved['settings']['rating_max'],4.2)
        self.assertEqual(saved['settings']['branches_min'],4)
        self.assertEqual(len(saved['results']),1)
        c=saved['results'][0]
        _,imported,_=self.request('/api/import','POST',{'job_id':j['id'],'keys':[c['key']]})
        self.assertEqual(imported['imported'],1)
        _,leads,_=self.request('/api/leads')
        self.assertEqual(leads[0]['branch_evidence'],c['branch_evidence'])
        self.assertEqual(leads[0]['branches_min'],4)
        self.assertEqual(leads[0]['rating_scope'],'selected_branch')
        for bad in ({'rating_max':4,'rating_min':4.2},{'branches_min':4,'hide_networks':True}):
            self.assertEqual(self.request('/api/jobs','POST',{'kind':'maps','settings':BASE|bad})[0],400)

if __name__ == '__main__': unittest.main()
