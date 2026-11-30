"""TESTONLY offline target continuation on observed streets."""
import json
import threading
import unittest
from urllib.parse import unquote
import maps_reader as m
from test_maps_reader import row
BASE=dict(query='цветы',city='Москва',limit=10,until_target=True,discovery_passes=1,budget_seconds=10)
def rows(start,count=2):
    return [row(str(i))|dict(title='TESTONLY '+str(i),fullAddress=f'Россия, Москва, Улица {i}, 1') for i in range(start,start+count)]

class TargetContinuationTests(unittest.TestCase):
    def test_query_cap_also_includes_network_verification_queries(self):
        data=[row(str(100+i),chain={'id':f'TESTONLY-chain{i}'})|dict(title=f'TESTONLY Network {i}',fullAddress=f'Россия, Москва, Улица {i}, 1') for i in range(65)]
        calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps(data if len(calls)==1 else [data[(len(calls)-2)%len(data)]])
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'branches_min':3},lambda _:None,threading.Event())
        self.assertEqual(len(calls),60)
        self.assertEqual(result['summary']['reason'],'discovery_cap')

    def run_pages(self,pages,settings=None,hook=None):
        calls=[];event=threading.Event();clock=[0]
        def fetch(url):
            calls.append(unquote(url))
            if hook:hook(len(calls),event,clock)
            value=pages[min(len(calls)-1,len(pages)-1)]
            if isinstance(value,Exception):raise value
            return json.dumps(value,ensure_ascii=False)
        result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:clock[0]).run(BASE|(settings or {}),lambda _:None,event)
        return result,calls
    def test_two_to_ten_exact_quota(self):
        result,calls=self.run_pages([rows(100),rows(102),rows(104),rows(106),rows(108,5)])
        self.assertEqual(len(result['results']),10)
        self.assertEqual(len(calls),5)
        self.assertEqual(result['status'],'completed')
    def test_repeat_and_unavailable_do_not_discard_remaining_frontier(self):
        first=rows(100,4)
        result,calls=self.run_pages([first,first,m.p.Unavailable('TESTONLY unavailable'),rows(104,6)])
        self.assertEqual(len(result['results']),10)
        self.assertEqual(len(calls),4)
    def test_more_than_five_streets_and_new_page_seeds(self):
        first=rows(100,8)
        result,calls=self.run_pages([first]*7+[rows(108)])
        self.assertEqual(len(result['results']),10)
        self.assertEqual(len(calls),8)
    def test_no_new_frontier_exhaustion_is_finite_and_partial(self):
        result,calls=self.run_pages([rows(100)])
        self.assertEqual(len(calls),3)
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['summary']['reason'],'source_exhausted')
    def test_deadline_cancel_blocked_stop_without_alternatives(self):
        for mode in ('deadline','cancel','blocked'):
            def hook(n,event,clock):
                if n!=2:return
                if mode=='deadline':clock[0]=10
                if mode=='cancel':event.set()
            result,calls=self.run_pages([rows(100),m.p.Blocked('TESTONLY blocked') if mode=='blocked' else rows(102)],hook=hook)
            self.assertEqual(len(calls),2)
            self.assertEqual(result['summary']['reason'],{'deadline':'deadline','cancel':'cancelled','blocked':'source_unavailable'}[mode])
            self.assertEqual(len(result['results']),2)
    def test_unique_public_query_safety_cap(self):
        result,calls=self.run_pages([rows(i*2) for i in range(70)],settings={'limit':100,'rating_max':4})
        self.assertEqual(len(calls),60)
        self.assertEqual(len(set(calls)),60)
        self.assertEqual(result['summary']['reason'],'discovery_cap')
        self.assertEqual(result['results'],[])

    def test_blocked_site_prevents_other_candidate_or_street_requests(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:return json.dumps(rows(100)+[row('200',url='https://testonly.example/'),row('201',url='https://other.example/')])
            return '<div class="smartcaptcha">TESTONLY</div>'
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE,lambda _:None,threading.Event())
        self.assertEqual(len(calls),2)
        self.assertEqual(len(result['results']),2)
        self.assertEqual(result['summary']['reason'],'source_unavailable')

    def test_legacy_blocked_site_also_stops_later_alternatives(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:return json.dumps([row('200',url='https://testonly.example/'),row('201',url='https://other.example/')])
            return '<div class="smartcaptcha">TESTONLY</div>'
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|{'until_target':False},lambda _:None,threading.Event())
        self.assertEqual(len(calls),2)
        self.assertEqual(result['summary']['reason'],'source_unavailable')

if __name__=='__main__':unittest.main()
