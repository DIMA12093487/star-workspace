"""TESTONLY full Reader regressions; no public requests or production Store."""
import json
import threading
import unittest
import maps_reader as m
from test_network_seeds import branch
from test_measured_speed import SETTINGS

class NetworkSearchSpeedTests(unittest.TestCase):
    def test_trusted_eligible_sibling_precedes_unknown_detail_without_dropping_fallback(self):
        calls=[]
        unknown=branch(101,0,title='TESTONLY')|dict(chain={'id':'123'})
        weak=branch(103,3.5,title='TESTONLY')|dict(chain={'id':'123'})
        high=branch(102,5,title='TESTONLY')|dict(chain={'id':'123'})
        def fetch(url):
            calls.append(url)
            return json.dumps([unknown,high,weak])
        settings=SETTINGS|dict(branches_enabled=True,branches_min=3)
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
        self.assertEqual([c['key'] for c in out['results']],['org:103'])
        self.assertEqual([u for u in calls if '/org/' in u],[],calls)
        self.assertEqual({v['org_id'] for v in out['results'][0]['branch_evidence']},{'101','102','103'})

    def test_network_queue_prefers_observed_weak_seed_before_unproven_chains(self):
        calls=[]
        unknown=branch(101,0,title='UNKNOWN')|dict(chain={'id':'999'})
        low=branch(201,3.5,title='LOW')|dict(chain={'id':'123'})
        siblings=[branch(i,5,title='LOW')|dict(chain={'id':'123'}) for i in (202,203)]
        def fetch(url):
            calls.append(url)
            return json.dumps([unknown,low]+siblings)
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS|dict(branches_enabled=True,branches_min=3),lambda _:None,threading.Event())
        self.assertEqual([c['key'] for c in out['results']],['org:201'])
        self.assertFalse(any('UNKNOWN' in u for u in calls),calls)
        self.assertIn('101',{r['id'] for r in out['checkpoint']['pendingcandidates']})

    def test_complete_ten_with_latest_network_contact_settings_has_bounded_unknown_work(self):
        from urllib.parse import unquote,urlparse
        calls=[]; groups={}; roots=[]
        for n in range(50):
            rows=[branch(10000+n*10+i,0,title='UNKNOWN'+str(n))|dict(chain={'id':str(1000+n)}) for i in range(3)]
            groups['UNKNOWN'+str(n)]=rows;roots.append(rows[0])
        expected=[]
        for n in range(10):
            rows=[branch(20000+n*10+i,3.5 if i==0 else 5,title='LOW'+str(n))|dict(chain={'id':str(2000+n)},urls=['https://t.me/testonlybusiness'+str(n)]) for i in range(3)]
            groups['LOW'+str(n)]=rows;roots.extend(rows);expected.append('org:'+str(20000+n*10))
        def fetch(url):
            calls.append(url)
            if '/org/' in url:
                oid=url.rstrip('/').split('/')[-1]
                return json.dumps([v for rows in groups.values() for v in rows if v['id']==oid])
            term=unquote(urlparse(url).path.split('/search/',1)[1].strip('/'))
            return json.dumps(groups.get(term,roots))
        settings=SETTINGS|dict(query='',queries=[],limit=10,rating_enabled=True,rating_max=3.9,include_unrated=True,
            reviews_enabled=False,branches_enabled=True,branches_min=3,include_moscow_region=True,
            smart_search=True,discovery_passes=6,budget_seconds=600,contact_filters_version=1,
            telegram_required=True,whatsapp_required=True,vk_required=True,email_required=True,message_match='any')
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
        self.assertEqual(out['status'],'completed')
        self.assertEqual({c['key'] for c in out['results']},set(expected))
        self.assertEqual(out['progress']['prepared'],10)
        self.assertTrue(all(c['telegram'] and c['branches_min']>=3 for c in out['results']))
        self.assertLessEqual(len(calls),30,calls)

if __name__=='__main__':unittest.main()
