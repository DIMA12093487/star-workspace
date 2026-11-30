"""Offline only: no network, DB, sends, or service lifecycle."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row


def settings(**kw):
    return m.validate_settings(dict(query='цветы',city='Москва',limit=2,ranges_mode=True,until_target=True,finish_target=True,contact_filters_version=2,phone_required=True,branches_enabled=False,rating_enabled=False,reviews_enabled=False,reviews_max_enabled=False)|kw)


class IntegratedPipeline(unittest.TestCase):
    def test_full_preparation_window_keeps_discovering_until_raw_queue_bound(self):
        started=threading.Event();discovered=threading.Event()
        def source(url):
            if 'page=3' in url:
                self.assertTrue(started.wait(3))
                discovered.set()
                return json.dumps([row('998',url='https://last.example/')])
            if 'page=2' in url:
                return json.dumps([row('999',url='https://second.example/')])+'<a href="?page=3">3</a>'
            return json.dumps([row(str(i),url=f'https://c{i}.example/') for i in range(901,909)])+'<a href="?page=2">2</a>'
        def contacts(url):
            started.set();self.assertTrue(discovered.wait(3),'full preparation window stopped producer before raw queue bound')
            return '<p>TESTONLY</p>'
        updates=[]
        result=m.Reader(fetch=source,sheets=lambda:set(),contact_workers=2,contact_fetch_factory=lambda:contacts).run(settings(),updates.append,threading.Event())
        self.assertLessEqual(max(u['progress']['contacts_checking'] for u in updates),2)
        self.assertTrue(discovered.is_set())
        self.assertEqual(len(result['results']),2)

    def test_discovery_overlaps_website_and_missing_card_phone_is_not_rejected(self):
        started=threading.Event(); second_page=threading.Event(); calls=[]
        def source(url):
            calls.append(url)
            if 'page=2' in url:
                self.assertTrue(started.wait(3),'preparation did not start before next discovery')
                second_page.set()
                return json.dumps([row('902',url='https://second.example/')|{'title':'TESTONLY Two','phones':[]}])
            return json.dumps([row('901',url='https://first.example/')|{'phones':[]}])+ '<a href="?page=2">2</a>'
        def contacts(url):
            if 'first.example' in url:
                started.set(); self.assertTrue(second_page.wait(3),'producer blocked on slow website')
            return '<html>TESTONLY <a href="tel:+79900000000">Phone</a></html>'
        updates=[]
        reader=m.Reader(fetch=source,sheets=lambda:set(),contact_workers=2,contact_fetch_factory=lambda:contacts)
        result=reader.run(settings(),updates.append,threading.Event())
        self.assertEqual(result['status'],'completed',result['summary'])
        self.assertEqual({c['key'] for c in result['results']},{'org:901','org:902'})
        self.assertTrue(all(c['phones'] for c in result['results']))
        self.assertTrue(second_page.is_set())
        self.assertEqual(result['progress']['contact_qualified'],2)
        self.assertEqual(result['progress']['contact_inflight'],0)


class RefillPipeline(unittest.TestCase):
    def run_case(self, rows, contacts, opts=None, cancel=None, resume=None):
        self.updates=[]
        def source(url):
            if not url.startswith('https://yandex.ru/'):
                self.assertFalse(settings(**(opts or {}))['phone_required'], 'filtered worker must own contact I/O')
                return contacts(url)
            return json.dumps(rows)
        return m.Reader(fetch=source,sheets=lambda:set(),contact_workers=2,contact_fetch_factory=lambda:contacts).run(settings(**(opts or {})),self.updates.append,cancel or threading.Event(),resume=resume)

    def test_refills_past_raw_target_and_caps_unique_admission(self):
        rows=[row(str(i),url=f'https://c{i}.example/')|{'phones':[]} for i in range(901,910)]
        rows.insert(1,rows[0])
        def contacts(url):
            return '<html>TESTONLY no contacts</html>' if any(f'c{i}.' in url for i in (901,902,903)) else '<html>TESTONLY <a href="tel:+79900000000">phone</a></html>'
        result=self.run_case(rows,contacts)
        self.assertEqual(len(result['results']),2,result['summary'])
        self.assertTrue(all(c['key'] not in ('org:901','org:902','org:903') for c in result['results']))
        self.assertLessEqual(result['progress']['contact_peak_inflight'],4)
        self.assertTrue(all(len(u['results'])<=2 for u in self.updates))
        self.assertEqual(result['summary']['rejection_counts']['phone_required'],3)

    def test_stop_resume_preserves_company_work_and_dedupes(self):
        cancel=threading.Event(); calls=[]
        rows=[row('901',url='https://first.example/')|{'phones':[]},row('902',url='https://second.example/')|{'phones':[]}]
        def contacts(url):
            calls.append(url);cancel.set()
            return '<html>TESTONLY <a href="tel:+79900000000">phone</a></html>'
        first=self.run_case(rows,contacts,cancel=cancel)
        self.assertEqual(first['status'],'cancelled')
        self.assertTrue(first['checkpoint']['contact_pipeline'])
        def retry(url):return '<html>TESTONLY <a href="tel:+79900000000">phone</a></html>'
        second=self.run_case(rows,retry,resume=first['checkpoint'])
        self.assertEqual(len(second['results']),2,second['summary'])
        self.assertEqual(len({c['key'] for c in second['results']}),2)
        self.assertEqual(second['progress']['contacts_checking'],0)

    def test_unavailable_is_explicit_and_not_implicitly_retried(self):
        rows=[row('901',url='https://first.example/')|{'phones':[]}]
        def unavailable(url):raise m.p.Unavailable('TESTONLY HTTP 403')
        first=self.run_case(rows,unavailable)
        self.assertEqual(first['results'],[])
        self.assertEqual(first['summary']['rejection_counts'].get('contact_unavailable'),1)
        self.assertEqual(first['checkpoint']['contact_pipeline']['org:901']['stage'],'unavailable')
        def retry(url):self.fail('terminal source implicitly retried: '+url)
        second=self.run_case(rows,retry,resume=first['checkpoint'])
        self.assertEqual(second['results'],[])
        self.assertFalse(second['checkpoint']['contact_pipeline']['org:901']['row']['contact_preparation']['complete'])

    def test_typed_any_all_admission_after_real_public_pages(self):
        rows=[row('901',url='https://channel.example/'),row('902',url='https://person.example/'),row('903',url='https://community.example/')]
        documents={
            'https://channel.example/':'<a href="https://t.me/testchannel">TG</a><a href="mailto:office@channel.example">Email</a>',
            'https://person.example/':'<a href="https://t.me/testperson">TG</a><a href="https://vk.com/id123">VK</a><a href="mailto:office@person.example">Email</a>',
            'https://community.example/':'<a href="https://vk.com/club456">VK</a>',
            'https://t.me/testchannel':'<div class="tgme_page_extra">100 subscribers</div><a class="tgme_action_button_new">View in Telegram</a>',
            'https://t.me/testperson':'<a class="tgme_action_button_new">Send Message</a>',
            'https://vk.com/id123':'<p>TESTONLY</p>',
            'https://vk.com/club456':'<p>TESTONLY</p>',
        }
        cases=[({'telegram_required':True,'email_required':True,'message_match':'any'},{'org:901','org:902'}),
               ({'telegram_required':True,'email_required':True,'message_match':'all'},{'org:902'}),
               ({'telegram_channel_required':True},{'org:901'}),
               ({'vk_required':True},{'org:902'}),
               ({'vk_community_required':True},{'org:903'})]
        for opts,keys in cases:
            with self.subTest(opts=opts):
                calls=[]
                def contacts(url):calls.append(url);return documents[url]
                result=self.run_case(rows,contacts,dict(phone_required=False,limit=3)|opts)
                self.assertEqual({c['key'] for c in result['results']},keys,result['summary'])
                self.assertIn('https://t.me/testchannel',calls)
                self.assertIn('https://t.me/testperson',calls)
                self.assertEqual(result['progress']['qualified'],len(keys))

    def test_no_contact_filters_keeps_broad_collection_and_unavailable_contacts(self):
        rows=[row('901',url='https://first.example/')|{'phones':[]},row('902')|{'phones':[]}]
        calls=[]
        def contacts(url):calls.append(url);raise m.p.Unavailable('TESTONLY HTTP 403')
        result=self.run_case(rows,contacts,dict(phone_required=False))
        self.assertEqual(len(result['results']),2)
        self.assertEqual(calls,['https://first.example/'],'unavailable source must not be retried in the same run')
        self.assertEqual(result['progress']['accepted'],2)
        self.assertNotIn('contact_pipeline',result['checkpoint'])
        self.assertEqual(result['summary']['preparation_pending'],0)
        self.assertFalse(result['summary']['preparation_resumable'])
        self.assertEqual(result['status'],'completed')
        self.assertFalse(result['results'][0]['contact_preparation']['complete'])

    def test_accepted_unavailable_resume_preserves_evidence_without_implicit_retry(self):
        rows=[row('901',url='https://first.example/')]
        def unavailable(url):raise m.p.Unavailable('TESTONLY 403')
        first=self.run_case(rows,unavailable,dict(limit=1))
        self.assertEqual(first['status'],'completed')
        self.assertEqual(first['summary']['preparation_pending'],0)
        self.assertFalse(first['summary']['preparation_resumable'])
        calls=[]
        def retry(url):calls.append(url);return '<a href="tel:+79900000000">phone</a>'
        second=self.run_case(rows,retry,dict(limit=1),resume=first['checkpoint'])
        self.assertEqual(calls,[])
        self.assertFalse(second['results'][0]['contact_preparation']['complete'])
        self.assertTrue(set(first['results'][0]['phones']).issubset(second['results'][0]['phones']))
        self.assertEqual(second['status'],'completed')

    def test_target_stops_other_company_traversal_and_preserves_pending_work(self):
        second_started=threading.Event();admitted=threading.Event();calls=[]
        rows=[row('901',url='https://first.example/'),row('902',url='https://second.example/')]
        def contacts(url):
            calls.append(url)
            if 'first.example' in url:
                self.assertTrue(second_started.wait(3));return '<p>TESTONLY</p>'
            if url=='https://second.example/':
                second_started.set();self.assertTrue(admitted.wait(3))
                return '<a href="/contacts">Contacts</a>'
            self.fail('worker traversed after accepted target: '+url)
        def emit(change):
            if change['results']:admitted.set()
        result=m.Reader(fetch=lambda _:json.dumps(rows),sheets=lambda:set(),contact_workers=2,contact_fetch_factory=lambda:contacts).run(settings(limit=1),emit,threading.Event())
        self.assertEqual(len(result['results']),1)
        self.assertNotIn('https://second.example/contacts',calls)
        self.assertIn('org:902',result['checkpoint']['contact_pipeline'])
        self.assertEqual(result['progress']['contacts_checking'],0)

    def test_business_network_qualification_and_contact_refill_keep_actual_weak_branch(self):
        rows=[row('901',chain={'id':'77'},url='https://high.example/')|{'title':'TESTONLY Network','ratingData':{'ratingValue':5,'reviewCount':20}},
              row('902',chain={'id':'77'},url='https://weakmissing.example/')|{'title':'TESTONLY Network','fullAddress':'Россия, Москва, Тестовая, 2','ratingData':{'ratingValue':3.9,'reviewCount':20}},
              row('903',chain={'id':'77'},url='https://weakready.example/')|{'title':'TESTONLY Network','fullAddress':'Россия, Москва, Тестовая, 3','ratingData':{'ratingValue':3.8,'reviewCount':20}}]
        calls=[]
        def contacts(url):
            calls.append(url)
            return '<a href="mailto:office@weakready.example">Email</a>' if 'weakready' in url else '<p>TESTONLY</p>'
        result=self.run_case(rows,contacts,dict(limit=1,phone_required=False,email_required=True,branches_enabled=True,branches_min=3,rating_enabled=True,rating_max=4))
        self.assertEqual([c['key'] for c in result['results']],['org:903'],result['summary'])
        self.assertEqual(result['results'][0]['rating'],3.8)
        self.assertEqual(result['results'][0]['branches_min'],3)
        self.assertNotIn('https://high.example/',calls)

    def test_pending_resume_preserves_manual_fields_optout_and_fingerprint(self):
        from search_checkpoint import seal_checkpoint
        rows=[row('901',url='https://first.example/')]
        cancel=threading.Event()
        def stop_fetch(url):cancel.set();return '<p>TESTONLY</p>'
        opts=dict(phone_required=False,email_required=True,limit=1)
        first=self.run_case(rows,stop_fetch,opts,cancel=cancel)
        checkpoint=first['checkpoint'];checkpoint.pop('checksum')
        pending=checkpoint['contact_pipeline']['org:901']['row']
        pending.update(manual_lock=True,optout=True,locked_fields=['emails'],emails=['manual@first.example'])
        checkpoint=seal_checkpoint(settings(**opts),checkpoint)
        result=self.run_case(rows,lambda _:'<a href="mailto:auto@first.example">Email</a>',opts,resume=checkpoint)
        c=result['results'][0]
        self.assertEqual(c['emails'],['manual@first.example'])
        self.assertTrue(c['optout']);self.assertTrue(c['manual_lock'])
        self.assertEqual(checkpoint['settingsfingerprint'],result['checkpoint']['settingsfingerprint'])

    def test_production_manager_enables_pipeline_with_independent_clients(self):
        import server
        from pathlib import Path
        from unittest.mock import patch
        manager=object.__new__(server.Manager)
        manager.search_known=lambda _:set()
        with patch.object(server,'production_maps_gate'):
            reader=manager._production_reader(Path('TESTONLY-job'))
        self.assertEqual(reader.contact_workers,2)
        a=reader.contact_fetch_factory().__self__;b=reader.contact_fetch_factory().__self__
        self.assertIsNot(a,b)
        self.assertIsInstance(a,m.SafeHTTP)


if __name__=='__main__':unittest.main()
