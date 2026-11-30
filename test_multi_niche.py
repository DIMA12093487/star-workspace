"""Offline multi-niche contract and global reader scheduling tests."""
import json
import threading
import unittest
from urllib.parse import quote
import maps_reader as m
from exports import export_job
from test_maps_reader import row


class ContractTests(unittest.TestCase):
    def test_normalized_primary_and_legacy(self):
        s=m.validate_settings(dict(city='Москва',queries=[' Цветы ', 'ЦВЕТЫ', 'Кафе']))
        self.assertEqual(s['queries'],['Цветы','Кафе'])
        self.assertEqual(s['query'],'Цветы')
        self.assertEqual(m.validate_settings(dict(city='Москва',query='ignored',queries=['Кафе']))['query'],'Кафе')
        self.assertNotIn('queries',m.validate_settings(dict(city='Москва',query='цветы')))

    def test_invalid_queries_rejected(self):
        for values in (None,'цветы',{},['x']*21,[None],[1],[True],[''],[' '],['x'*121],['x\ny'],['https://x.ru'],['WWW.x.ru'],['good',False]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                m.validate_settings(dict(query='цветы',city='Москва',queries=values))
        for value in (None,1,'', 'https://x.ru'):
            with self.subTest(primary=value), self.assertRaises(ValueError):
                m.validate_settings(dict(query=value,city='Москва',queries=['цветы']))

    def test_export_queries_allowlist(self):
        s=m.validate_settings(dict(city='Москва',queries=['цветы','кафе']))
        payload,_,_=export_job(dict(id='multi',settings=s|{'secret':'HIDDEN'},results=[],summary={'discovery':[dict(query_niche='кафе',url='https://yandex.ru/maps/',status='parsed',secret='HIDDEN')]}),'json')
        saved=json.loads(payload)
        self.assertEqual(saved['settings']['queries'],['цветы','кафе'])
        self.assertEqual(saved['summary']['discovery'][0]['query_niche'],'кафе')
        self.assertNotIn('HIDDEN',payload.decode())


class RuntimeTests(unittest.TestCase):
    def run_search(self,fetch,**changes):
        calls=[]
        def tracked(url):
            calls.append(url)
            return fetch(url)
        settings=dict(city='Москва',queries=['цветы','кафе'],limit=10,until_target=True)|changes
        result=m.Reader(fetch=tracked,sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
        return result,calls

    def root(self,niche):
        return 'https://yandex.ru/maps/213/moscow/search/'+quote(niche+' Москва',safe='')+'/'

    def test_roots_before_pagination_and_scoped_streets(self):
        first=self.root('цветы'); second=self.root('кафе')
        def fetch(url):
            if url==first: return json.dumps([row('101')])+'<a href="?page=2" rel="next">next</a>'
            if url==second: return json.dumps([row('102')])
            return json.dumps([row('101')])
        result,calls=self.run_search(fetch)
        self.assertEqual(calls[:2],[first,second])
        self.assertIn(first+'?page=2',calls)
        for niche in ('цветы','кафе'):
            self.assertIn('https://yandex.ru/maps/213/moscow/search/'+quote(niche+' Москва Тестовая',safe='')+'/',calls)
        self.assertEqual(len(result['results']),2)
        self.assertEqual(result['progress']['reviewed'],2)
        self.assertEqual([d['query_niche'] for d in result['summary']['discovery'][:2]],['цветы','кафе'])

    def test_global_goal_and_org_dedup(self):
        def fetch(url):
            return json.dumps([row('101'),row('102')]) if url==self.root('цветы') else json.dumps([row('101'),row('103'),row('104')])
        result,calls=self.run_search(fetch,limit=3)
        self.assertEqual([r['key'] for r in result['results']],['org:101','org:102','org:103'])
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['progress']['reviewed'],3)
        self.assertEqual(len(calls),2)

    def test_unavailable_root_does_not_stop_other_niche(self):
        def fetch(url):
            if url==self.root('цветы'): raise m.p.Unavailable('TESTONLY missing niche')
            return json.dumps([row('102')])
        result,calls=self.run_search(fetch,limit=1,until_target=False)
        self.assertEqual(len(calls),2)
        self.assertEqual([r['key'] for r in result['results']],['org:102'])

    def test_global_chain_and_history_dedup(self):
        a=row('101',chain={'id':'TESTONLY-shared'})
        b=row('102',chain={'id':'TESTONLY-shared'})|{'fullAddress':'Москва, Тестовая, 2'}
        def fetch(url):
            if url==self.root('цветы'): return json.dumps([a])
            if url==self.root('кафе'): return json.dumps([b])
            return json.dumps([a,b])
        result,calls=self.run_search(fetch,branches_min=2,until_target=False)
        self.assertEqual(len(result['results']),1)
        self.assertEqual(result['summary']['rejection_counts'].get('duplicate_chain'),1)
        local=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:{'chain:TESTONLY-shared'})
        result=local.run(dict(city='Москва',queries=['цветы','кафе'],branches_min=2),lambda _:None,threading.Event())
        self.assertEqual(result['results'],[])
        self.assertEqual(result['summary']['rejection_counts']['already_known'],2)

    def test_same_chain_across_niches_is_once_without_branch_filter(self):
        def fetch(url):
            oid='101' if url==self.root('цветы') else '102'
            return json.dumps([row(oid,chain={'id':'TESTONLY-shared'})])
        result,calls=self.run_search(fetch,until_target=False,branches_enabled=False)
        self.assertEqual(calls,[self.root('цветы'),self.root('кафе')])
        self.assertEqual(len(result['results']),1)
        self.assertEqual(result['summary']['rejection_counts']['duplicate_chain'],1)

    def test_shared_budget_and_cancellation(self):
        for mode in ('deadline','cancelled'):
            with self.subTest(mode=mode):
                event=threading.Event(); clock=[0]; calls=[]
                def fetch(url):
                    calls.append(url)
                    if mode=='deadline': clock[0]=10
                    else: event.set()
                    return json.dumps([row()])
                result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:clock[0]).run(dict(city='Москва',queries=['цветы','кафе'],budget_seconds=10),lambda _:None,event)
                self.assertEqual(result['summary']['reason'],mode)
                self.assertEqual(len(calls),1)
                self.assertEqual(result['results'],[])

    def test_legacy_reader_unchanged(self):
        calls=[]
        result=m.Reader(fetch=lambda url:(calls.append(url) or json.dumps([row()])),sheets=lambda:set()).run(dict(query='цветы',city='Москва'),lambda _:None,threading.Event())
        self.assertEqual(calls,[self.root('цветы')])
        self.assertEqual([r['key'] for r in result['results']],['org:101'])
        self.assertEqual(result['summary']['requested'],10)

    def test_blocked_stops_all(self):
        def fetch(url): raise m.p.Blocked('TESTONLY blocked')
        result,calls=self.run_search(fetch)
        self.assertEqual(len(calls),1)
        self.assertEqual(result['status'],'failed')


if __name__=='__main__': unittest.main()
