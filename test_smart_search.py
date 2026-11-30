"""TESTONLY deterministic search scheduling; never contacts live sources."""
import json
import threading
import unittest
from urllib.parse import unquote
import maps_reader as m
from test_maps_reader import row

BASE=dict(query='автосервис',city='Москва',limit=1,rating_max=4,branches_min=3,discovery_passes=2,budget_seconds=10)

def branch(oid,chain,rating=5,street='Проверочная улица'):
    return row(str(oid),chain={'id':chain}) | {'title':'TESTONLY '+chain,'ratingData':{'ratingValue':rating,'reviewCount':20},'fullAddress':f'Россия, Москва, {street}, {oid}'}

class SmartSearchTests(unittest.TestCase):
    def test_smart_search_is_explicit_strict_and_legacy_defaults_stay_off(self):
        self.assertIs(m.validate_settings(BASE).get('smart_search'),False)
        self.assertIs(m.validate_settings(BASE|{'smart_search':True})['smart_search'],True)
        for value in ('true',1,None,[]):
            with self.subTest(value=value),self.assertRaises(ValueError):m.validate_settings(BASE|{'smart_search':value})

    def test_breadth_first_finds_later_weak_network_within_same_budget(self):
        roots=[branch(101,'ROOT-A'),branch(102,'ROOT-C')]
        good=branch(201,'LATER-B',3.5,street='Другая улица')
        def run(smart):
            clock=[0.0];calls=[]
            def fetch(url):
                text=unquote(url);calls.append(text)
                if 'автосервис Москва' in text:
                    clock[0]+=1
                    return json.dumps(roots if len(calls)==1 else [good],ensure_ascii=False)
                clock[0]+=5.5
                chain='LATER-B' if 'LATER-B' in text else ('ROOT-A' if 'ROOT-A' in text else 'ROOT-C')
                return json.dumps([branch(300+i,chain,3.5 if chain=='LATER-B' and i==0 else 5) for i in range(3)],ensure_ascii=False)
            result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:clock[0]).run(BASE|{'smart_search':smart},lambda _:None,threading.Event())
            return result,calls
        control,_=run(False)
        self.assertEqual(control['results'],[])
        self.assertEqual(control['summary']['reason'],'deadline')
        result,calls=run(True)
        self.assertEqual([x['key'] for x in result['results']],['org:201'])
        self.assertEqual(result['summary']['reason'],'limit_reached')
        self.assertIn('автосервис Москва Проверочная улица',calls[1])
        self.assertTrue(all('ROOT-A/' not in c and 'ROOT-C/' not in c for c in calls[2:]))

    def test_captcha_during_early_coverage_stops_before_any_network_lookup(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if len(calls)==1:return json.dumps([branch(101,'ROOT-A')],ensure_ascii=False)
            if len(calls)==2:return '<div class="smartcaptcha">TESTONLY</div>'
            return '<html>TESTONLY no business data</html>'
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'smart_search':True},lambda _:None,threading.Event())
        self.assertEqual(len(calls),2,'do not continue to other URLs after an explicit source challenge')
        self.assertEqual(result['summary']['reason'],'source_unavailable')
        self.assertEqual(result['results'],[])

    def test_sufficient_cheap_point_matches_do_not_trigger_extra_discovery(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps([branch(101,'ROOT-A',3.5)],ensure_ascii=False)
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'smart_search':True,'branches_min':1},lambda _:None,threading.Event())
        self.assertEqual(len(result['results']),1)
        self.assertEqual(len(calls),1,'the target is already observable without more search pages')

    def test_json_export_preserves_search_plan_setting(self):
        from exports import export_job
        data,_,_=export_job({'id':'TESTONLY-smart-search','results':[],'settings':BASE|{'smart_search':True}},'json')
        self.assertIs(json.loads(data)['settings'].get('smart_search'),True)

    def test_high_rated_seed_still_discovers_weak_sibling(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps([branch(101,'ROOT-A')] if len(calls)==1 else [branch(201,'ROOT-A'),branch(202,'ROOT-A'),branch(203,'ROOT-A',3.5)],ensure_ascii=False)
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'smart_search':True,'discovery_passes':1},lambda _:None,threading.Event())
        self.assertEqual([r['key'] for r in result['results']],['org:203'])
        self.assertEqual(len(calls),2)

    def test_smart_search_keeps_dedup_geo_branch_and_phone_requirements(self):
        variants=[({'chain':{'id':'other'}},set()),({'status':'closed'},set()),({'fullAddress':'Россия, Химки, Проверочная улица, 203'},set()),({'phones':[]},set()),({}, {'org:203'})]
        for changes,known in variants:
            with self.subTest(changes=changes,known=known):
                calls=[]
                def fetch(url):
                    calls.append(url)
                    return json.dumps([branch(101,'ROOT-A')] if len(calls)==1 else [branch(201,'ROOT-A'),branch(202,'ROOT-A'),branch(203,'ROOT-A',3.5)|changes],ensure_ascii=False)
                result=m.Reader(fetch=fetch,sheets=lambda:known).run(BASE|{'smart_search':True,'discovery_passes':1,'phone_required':True},lambda _:None,threading.Event())
                self.assertEqual(result['results'],[])
                self.assertEqual(sum(result['summary']['rejection_counts'].values()),result['progress']['rejected'])

    def test_smart_geography_uses_spread_real_streets_not_first_cluster(self):
        rows=[branch(101+i,'ROOT-A',street=f'Ближняя улица {i}')|{'coordinates':[37+i*.00001,55],'compositeAddress':{'street':f'Ближняя улица {i}'}} for i in range(5)]
        rows += [branch(201+i,'ROOT-A',street=f'Дальняя улица {i}')|{'coordinates':coords,'compositeAddress':{'street':f'Дальняя улица {i}'}} for i,coords in enumerate(([38.7434,55],[37.5387,55.9511],[35.5895,55.5878],[35.5895,54.4122],[37.5387,54.0489]))]
        def run(smart):
            return m.Reader(fetch=lambda _:json.dumps(rows,ensure_ascii=False),sheets=lambda:set()).run(BASE|{'smart_search':smart,'discovery_passes':6},lambda _:None,threading.Event())
        legacy=run(False)['summary']['discovery']
        self.assertTrue(all(d['seed']['refinement'].startswith('Ближняя') for d in legacy[1:]))
        smart=run(True)['summary']['discovery']
        self.assertEqual(len(smart),6)
        self.assertTrue(all(d['seed'].get('strategy')=='spatially_spread' for d in smart[1:]))
        self.assertEqual({d['seed']['org_id'] for d in smart[1:]},{str(201+i) for i in range(5)})
        self.assertTrue(all(d['seed']['source_url']==smart[0]['url'] for d in smart[1:]))
        self.assertTrue(all('автосервис Москва' in unquote(d['url']) for d in smart))

if __name__=='__main__':unittest.main()
