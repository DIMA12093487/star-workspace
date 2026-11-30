"""Offline fixtures for business-first collection; never live network."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

BASE=dict(query='цветы',city='Москва',limit=2,ranges_mode=True,until_target=True,smart_search=True,budget_seconds=100)

def business(oid, **changes):
    return row(str(oid),url=f'https://business{oid}.example/') | dict(fullAddress='Россия, Москва, TESTONLY',title=f'TESTONLY {oid}') | changes

def listing(rows, next_page=None):
    return '<script type="application/json">'+json.dumps(rows)+'</script>'+ (f'<a href="?page={next_page}">{next_page}</a>' if next_page else '')

class TwoPhaseTests(unittest.TestCase):
    def run_case(self, fetch, settings=None, emit=None, event=None, clock=None, known=None):
        return m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:known or set(),clock=clock).run(BASE | (settings or {}),emit or (lambda _:None),event or threading.Event())

    def test_all_shortlisted_published_before_first_contact_and_updated_in_place(self):
        calls=[]; updates=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:
                return listing([business(101)],2) if '?page=' not in url else listing([business(102)])
            self.assertTrue(any(len(u['results'])==2 and all(r['preparation_status']=='pending' for r in u['results']) for u in updates))
            return '<p>TESTONLY no contacts</p>'
        result=self.run_case(fetch,emit=updates.append)
        self.assertEqual(len(result['results']),2)
        self.assertIn('?page=2',calls[1])
        self.assertEqual([r['preparation_status'] for r in result['results']],['ready','ready'])
        self.assertEqual(result['progress']['shortlisted'],2)
        self.assertEqual(result['progress']['prepared'],2)
        self.assertEqual(result['summary']['collection']['pending'],0)
        self.assertTrue(any(u['progress']['stage']=='preparing' for u in updates))

    def test_collection_budget_reserves_shared_deadline_for_partial_shortlist(self):
        now=[0]; calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:
                if '?page=' not in url: return listing([business(101)],2)
                now[0]=76
                return listing([business(102)],3)
            self.assertLess(now[0],100)
            return '<p>TESTONLY</p>'
        result=self.run_case(fetch,settings={'limit':10},clock=lambda:now[0])
        self.assertEqual(result['summary']['collection']['reason'],'collection_budget')
        self.assertEqual(result['progress']['prepared'],1)
        self.assertEqual(len(calls),3)
        self.assertEqual(result['results'][0]['preparation_status'],'ready')

    def test_saved_required_contacts_do_not_filter_modern_or_infer_social(self):
        def fetch(url):
            return listing([business(101,phones=[],url=None),business(102)]) if 'yandex.ru' in url else '<p>TESTONLY no contacts</p>'
        flags=dict(phone_required=True,telegram_required=True,whatsapp_required=True,email_required=True)
        result=self.run_case(fetch,flags)
        self.assertEqual(len(result['results']),2)
        self.assertEqual(result['summary']['rejection_counts'],{})
        self.assertTrue(all(not c['telegram'] and not c['whatsapp'] for c in result['results']))
        self.assertTrue(all(c['registration_status']=='pending' for c in result['results']))
        legacy=self.run_case(fetch,flags | dict(ranges_mode=False,limit=1))
        self.assertEqual(legacy['results'],[])

    def test_optional_observed_contact_page_is_same_host_bounded_and_preserves_phone(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url: return listing([business(101)])
            if url.endswith('/contacts'): return '<a href="mailto:office@business101.example">Email</a><a href="https://t.me/testonly">TG</a><a href="https://wa.me/79990000000">WA</a><a href="https://vk.com/testonly">VK</a>'
            return '<a href="https://other.example/contacts">Contacts</a><a href="/contacts">Контакты</a><a href="/contact-two">Contacts</a>'
        result=self.run_case(fetch,{'limit':1})
        c=result['results'][0]
        self.assertEqual(calls[1:],['https://business101.example/','https://business101.example/contacts'])
        self.assertEqual(c['emails'],['office@business101.example'])
        self.assertEqual(c['telegram'],['https://t.me/testonly'])
        self.assertTrue(c['phones'] and c['whatsapp'] and c['vk'])

    def test_global_multiniche_goal_dedup_and_initial_roots_before_contacts(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' not in url: return '<p>TESTONLY</p>'
            if len(calls)==1: return listing([business(100),business(101,chain={'id':'test-chain'})],2)
            if len(calls)==2: return listing([business(101,chain={'id':'test-chain'}),business(102,chain={'id':'test-chain'}),business(103)],2)
            self.fail('goal reached: no extension should be fetched')
        result=self.run_case(fetch,{'queries':['цветы','салоны'],'limit':2},known={'org:100'})
        self.assertEqual([c['key'] for c in result['results']],['org:101','org:103'])
        self.assertTrue(all('yandex.ru' in u for u in calls[:2]))
        self.assertEqual(len(result['summary']['discovery']),2)

    def test_sparse_ssr_zero_never_qualifies_when_detail_unverified(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return listing([business(101,ratingData={'ratingValue':0,'reviewCount':0,'ratingCount':0})])
        result=self.run_case(fetch,{'limit':1})
        self.assertEqual(result['results'],[])
        self.assertEqual(result['summary']['rejection_counts']['rating_unverified'],1)
        self.assertTrue(all('yandex.ru' in u for u in calls))

    def test_cancel_and_deadline_keep_published_shortlist_pending(self):
        for stop in ('cancelled','deadline'):
            with self.subTest(stop=stop):
                event=threading.Event(); now=[0]; calls=[]
                def fetch(url):
                    calls.append(url)
                    return listing([business(101)],2)
                def emit(update):
                    if update['results']:
                        if stop=='cancelled': event.set()
                        else: now[0]=101
                result=self.run_case(fetch,event=event,emit=emit,clock=lambda:now[0])
                self.assertEqual(result['summary']['reason'],stop)
                self.assertEqual(result['results'][0]['preparation_status'],'pending')
                self.assertEqual(result['summary']['collection']['pending'],1)
                self.assertEqual(result['progress']['prepared'],0)
                self.assertEqual(len(calls),1)

    def test_real_block_stops_all_sources_and_preserves_pending(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if len(calls)==1: return listing([business(101)],2)
            return '<div class="smartcaptcha">TESTONLY</div>'
        result=self.run_case(fetch)
        self.assertEqual(result['summary']['reason'],'source_unavailable')
        self.assertEqual(len(calls),2)
        self.assertEqual(result['results'][0]['preparation_status'],'pending')
        self.assertEqual(result['summary']['collection']['pending'],1)

    def test_more_than_sixty_observed_pages_until_real_goal(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' not in url: return '<p>TESTONLY</p>'
            n=len(calls)
            data=business(100+n,ratingData={'ratingValue':4.9 if n<62 else 3.9,'reviewCount':20})
            return listing([data],n+1 if n<62 else None)
        result=self.run_case(fetch,{'limit':1,'rating_max':4})
        self.assertEqual(result['results'][0]['key'],'org:162')
        self.assertEqual(len(result['summary']['discovery']),62)
        self.assertEqual(result['summary']['reason'],'limit_reached')

    def test_discovery_continues_past_old_smart_cutoff(self):
        now=[0]; calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' not in url: return '<p>TESTONLY</p>'
            if len(calls)==1:
                now[0]=40
                return listing([business(101,ratingData={'ratingValue':5,'reviewCount':20})],2)
            return listing([business(102)])
        result=self.run_case(fetch,{'limit':1,'rating_max':4.9},clock=lambda:now[0])
        self.assertEqual(result['results'][0]['key'],'org:102')
        self.assertIn('?page=2',calls[1])

    def test_site_failure_retains_business_phone_and_marks_partial(self):
        def fetch(url):
            if 'yandex.ru' in url: return listing([business(101)])
            raise m.p.Unavailable('TESTONLY offline')
        result=self.run_case(fetch,{'limit':1})
        self.assertEqual(len(result['results']),1)
        self.assertTrue(result['results'][0]['phones'])
        self.assertEqual(result['results'][0]['preparation_status'],'partial')
        self.assertEqual(result['summary']['collection']['partial'],1)

    def test_block_at_collection_budget_boundary_never_starts_preparation(self):
        now=[0]; calls=[]
        def fetch(url):
            calls.append(url)
            if len(calls)==1: return listing([business(101)],2)
            now[0]=76
            raise m.p.Blocked('TESTONLY genuine block')
        result=self.run_case(fetch,clock=lambda:now[0])
        self.assertEqual(result['summary']['reason'],'source_unavailable')
        self.assertEqual(len(calls),2)
        self.assertEqual(result['results'][0]['preparation_status'],'pending')

    def test_network_shortlist_selects_verified_weak_branch_without_contacts(self):
        updates=[]; calls=[]
        data=[business(100+i,chain={'id':'TEST-network'},title='TESTONLY Network',fullAddress=f'Россия, Москва, TESTONLY, {i}',ratingData={'ratingValue':5 if i==0 else 3.9,'reviewCount':20}) for i in range(3)]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url: return listing(data)
            self.assertTrue(any(u['results'] and u['results'][0]['preparation_status']=='pending' for u in updates))
            return '<p>TESTONLY no contacts</p>'
        result=self.run_case(fetch,{'limit':1,'branches_min':3,'rating_max':4,'email_required':True},emit=updates.append)
        c=result['results'][0]
        self.assertEqual(c['key'],'org:101')
        self.assertEqual(c['branches_min'],3)
        self.assertEqual(c['rating'],3.9)
        self.assertEqual(c['preparation_status'],'ready')
        self.assertEqual(len(c['branch_evidence']),3)
        self.assertNotIn('https://business100.example/',calls)

    def test_preparation_cancel_and_block_keep_all_results_without_false_ready(self):
        for stop in ('cancelled','blocked','deadline'):
            with self.subTest(stop=stop):
                event=threading.Event(); now=[0]; calls=[]
                def fetch(url):
                    calls.append(url)
                    if 'yandex.ru' in url: return listing([business(101),business(102)])
                    if stop=='cancelled': event.set()
                    elif stop=='deadline': now[0]=101
                    else: raise m.p.Blocked('TESTONLY genuine block')
                    return '<p>TESTONLY</p>'
                result=self.run_case(fetch,event=event,clock=lambda:now[0])
                self.assertEqual(len(result['results']),2)
                self.assertTrue(all(c['preparation_status']=='pending' for c in result['results']))
                self.assertEqual(result['progress']['prepared'],0)
                self.assertEqual(len(calls),2)

if __name__=='__main__': unittest.main()
