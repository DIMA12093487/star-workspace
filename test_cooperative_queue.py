"""Synthetic TESTONLY Reader contracts; network and production Store forbidden."""
import json
import re
import threading
import unittest
import maps_reader as m
from test_measured_speed import SETTINGS, seed

ROOT='https://yandex.ru/maps/213/moscow/search/TESTONLY%20%D0%9C%D0%BE%D1%81%D0%BA%D0%B2%D0%B0/'
OTHER=ROOT.replace('TESTONLY','OTHER')

class CooperativeQueueTests(unittest.TestCase):
    def test_new_root_gets_slot_after_four_consumer_requests(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==ROOT:return json.dumps([seed(str(n),0) for n in range(101,121)])
            if url==OTHER:return json.dumps([seed('201')])
            if '/org/' in url:
                oid=re.search(r'/([0-9]+)/',url)[1]
                return json.dumps([seed(oid,5)])
            self.fail('unobserved URL '+url)
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),lambda _:None,threading.Event())
        self.assertEqual([r['key'] for r in out['results']],['org:201'])
        self.assertLessEqual(calls.index(OTHER),5,calls)
        self.assertEqual(sum('/org/' in u for u in calls[:calls.index(OTHER)]),4)
        self.assertGreaterEqual(len(out['checkpoint']['pendingcandidates']),16)

    def test_oversized_response_tail_survives_json_resume(self):
        event=threading.Event()
        settings=SETTINGS|dict(limit=200)
        def emit(v):
            if v['progress']['candidates']==200:event.set()
        first=m.Reader(fetch=lambda u:json.dumps([seed(str(n)) for n in range(1000,1200)]),sheets=lambda:set()).run(settings,emit,event)
        cp=json.loads(json.dumps(first['checkpoint']))
        self.assertLessEqual(len(cp['pendingcandidates']),128)
        retained={r['id'] for r in cp['pendingcandidates']+cp['candidate_tail']}
        self.assertEqual(retained,{str(n) for n in range(1000,1200)})
        event.clear()
        out=m.Reader(fetch=lambda u:self.fail('unexpected HTTP '+u),sheets=lambda:set()).run(settings,lambda _:None,event,resume=cp)
        self.assertEqual(len({r['key'] for r in out['results']}),200)
        self.assertEqual(out['status'],'completed')

    def test_cancel_every_http_boundary_commits_detail_home_and_contact(self):
        raw=seed('101',0)|dict(urls=['https://testonly.example/'])
        detail=m.p.maps_url(m.parse_businesses(json.dumps([raw]))[0])
        pages={ROOT:json.dumps([raw]),detail:json.dumps([seed('101')]),
               'https://testonly.example/':'<a href="/contacts">Контакты</a>',
               'https://testonly.example/contacts':'<a href="https://t.me/testonlybusiness">TG</a>'}
        settings=SETTINGS|dict(contact_filters_version=1,telegram_required=True)
        for boundary in range(4):
            with self.subTest(boundary=boundary):
                event=threading.Event(); calls=[]
                def fetch(url):
                    calls.append(url)
                    if len(calls)==boundary+1:event.set()
                    if calls.count(url)>1:self.fail('repeated committed HTTP '+url)
                    return pages[url]
                reader=m.Reader(fetch=fetch,sheets=lambda:set())
                first=reader.run(settings,lambda _:None,event)
                self.assertEqual(first['status'],'cancelled')
                event.clear()
                out=reader.run(settings,lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
                self.assertEqual([r['key'] for r in out['results']],['org:101'])
                self.assertEqual(out['results'][0]['telegram'],['https://t.me/testonlybusiness'])
                self.assertEqual(calls,list(pages))

    def test_http_fairness_inside_contact_phase(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==ROOT:return json.dumps([seed(str(n))|dict(urls=['https://testonly.example/'+str(n)+'/']) for n in range(101,110)])
            if url==OTHER:return json.dumps([seed('201',5)])
            if url.endswith('/contacts'):return '<p>TESTONLY no channels</p>'
            return '<a href="contacts">Контакты</a>'
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS|dict(queries=['TESTONLY','OTHER'],contact_filters_version=1,telegram_required=True),lambda _:None,threading.Event())
        self.assertEqual(calls.index(OTHER),5,calls)
        self.assertEqual(out['results'],[])
        self.assertEqual(out['summary']['rejection_counts']['message_required'],9)

    def test_unknown_fifo_ages_even_with_trusted_priority(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==ROOT:return json.dumps([seed('101',0)]+[seed(str(n))|dict(phones=[]) for n in range(102,120)])
            return json.dumps([seed('101')])
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS|dict(contact_filters_version=1,phone_required=True),lambda _:None,threading.Event())
        self.assertEqual(out['results'][0]['key'],'org:101')
        self.assertEqual(out['progress']['reviewed'],4)
        self.assertEqual(len(calls),2)

    def test_block_stops_producer_and_consumer_without_alternatives(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==ROOT:return json.dumps([seed(str(n),0) for n in range(101,121)])
            raise m.p.Blocked('TESTONLY blocked')
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS|dict(queries=['TESTONLY','OTHER']),lambda _:None,threading.Event())
        self.assertEqual(len(calls),2)
        self.assertEqual(out['summary']['reason'],'source_unavailable')
        self.assertNotIn(OTHER,calls)

    def test_new_checkpoint_fields_validate_fail_closed(self):
        from search_checkpoint import seal_checkpoint,validate_checkpoint
        settings=m.validate_settings(SETTINGS)
        out=m.Reader(fetch=lambda u:json.dumps([seed('101')]),sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
        for field,bad in [('cooperative_queue',dict(slots='4',picks=0)),('candidate_tail',[{'id':'not-an-id'}]),('contact_documents',[])]:
            with self.subTest(field=field):
                cp=out['checkpoint']|{field:bad};cp.pop('checksum')
                with self.assertRaises(ValueError):validate_checkpoint(seal_checkpoint(settings,cp),settings)

if __name__=='__main__':unittest.main()
