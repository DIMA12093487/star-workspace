"""Offline only: explicit URL fixtures, never live workspace/network."""
import copy
import unittest
import maps_reader as m

class ContactPreparation(unittest.TestCase):
    def test_legacy_row_traverses_site_relevant_pages_and_social_and_resumes(self):
        import contact_preparation as cp
        row=dict(key='org:1',site='https://example.com',phones=['+79990000000'],emails=[],telegram=[],vk=[],whatsapp=[],evidence=[{'kind':'old_failure'}],manual_lock=True,optout=True)
        original=copy.deepcopy(row)
        pages={'https://example.com':'<a href="/about">О компании</a><a href="/contact">Контакты</a>',
               'https://example.com/about':'<a href="https://t.me/examplecompany">Telegram</a>',
               'https://example.com/contact':'<a href="mailto:office@example.com">Mail</a><a href="https://vk.com/examplecompany">VK</a>',
               'https://t.me/examplecompany':'<div class="tgme_page_description">Manager @testmanager</div>',
               'https://vk.com/examplecompany':'<div class="group_contacts"><div class="group_contact"><a href="https://vk.com/id123">Анна</a><div class="group_contact_status">Менеджер</div></div></div>',
               'https://t.me/testmanager':'<p>public</p>'}
        calls=[]
        def fetch(url):
            calls.append(url)
            return pages[url]
        cp.prepare_contacts(row,fetch=fetch)
        self.assertIn('office@example.com',row['emails'])
        self.assertIn('https://t.me/examplecompany',calls)
        self.assertIn('https://vk.com/examplecompany',calls)
        self.assertTrue(row['contact_preparation']['complete'])
        self.assertEqual(row['manual_lock'],original['manual_lock'])
        self.assertEqual(row['optout'],original['optout'])
        self.assertEqual(row['evidence'][0],original['evidence'][0])
        cp.prepare_contacts(row,fetch=lambda u:self.fail('repeat '+u))

    def test_future_legacy_reader_records_sources_and_traverses_public_social(self):
        import threading
        from test_preparation_completion import SETTINGS
        from test_two_phase_collection import business,listing
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:return listing([business(101)])
            if url=='https://business101.example/':return '<a href="/about">О компании</a>'
            if url.endswith('/about'):return '<a href="https://t.me/testcompany">TG</a>'
            if url=='https://t.me/testcompany':return '<div class="tgme_page_description">Manager @testmanager</div>'
            if url=='https://t.me/testmanager':return '<p>public</p>'
            self.fail(url)
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS|dict(limit=1),lambda _:None,threading.Event())
        self.assertIn('https://t.me/testcompany',calls)
        self.assertTrue(out['results'][0]['contact_preparation']['complete'])

    def test_exact_card_keeps_ad_site_and_fetches_main_official_root(self):
        import contact_preparation as cp
        from test_two_phase_collection import business,listing
        card='https://yandex.ru/maps/org/cdek/97379526487/'
        ad='https://partners.cdek.ru/?utm_source=maps_geo'
        main='https://www.cdek.ru/'
        row=dict(key='org:97379526487',site=ad,maps_url=card)
        raw=business(97379526487);raw['url']=ad;raw['urls']=[{'url':ad},{'url':main}]
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==card:return listing([raw])
            if url==main:return '<a href="/contacts">Контакты</a>'
            if url==main+'contacts':return '<a href="mailto:fixture-office@cdek.ru">TESTONLY office</a>'
            if url==ad:return '<p>Partners landing</p>'
            self.fail(url)
        cp.prepare_contacts(row,fetch=fetch)
        self.assertEqual(row['site'],ad)
        self.assertIn(main,[item['url'] for item in row['site_candidates']])
        self.assertIn(main+'contacts',calls)
        self.assertEqual(row['emails'],['fixture-office@cdek.ru'])
        self.assertEqual(calls.count(card),1)
        cp.prepare_contacts(row,fetch=lambda u:self.fail('repeat '+u))
        self.assertTrue(row['contact_preparation']['complete'])

    def test_page_cap_is_resumable_without_refetching_home(self):
        import contact_preparation as cp
        row=dict(site='https://example.com')
        calls=[]
        def fetch(url):
            calls.append(url)
            return '<a href="/contacts">Contacts</a>' if url=='https://example.com' else '<a href="mailto:sales@example.com">Mail</a>'
        cp.prepare_contacts(row,fetch=fetch,max_site_pages=1)
        self.assertFalse(row['contact_preparation']['complete'])
        self.assertEqual(row['contact_preparation']['queue'],['https://example.com/contacts'])
        cp.prepare_contacts(row,fetch=fetch,max_site_pages=1)
        self.assertTrue(row['contact_preparation']['complete'])
        self.assertEqual(calls,['https://example.com','https://example.com/contacts'])

    def test_cancelled_after_home_persists_decoded_step_and_resumes(self):
        import contact_preparation as cp
        row=dict(site='https://example.com');saved=[]
        def check():
            if row.get('emails'):raise m.p.Stopped('cancelled')
        def fetch(url):return '<a href="mailto:sales@example.com">Mail</a><a href="/contacts">Contacts</a>'
        with self.assertRaises(m.p.Stopped):cp.prepare_contacts(row,fetch=fetch,check=check,persist=lambda:saved.append(copy.deepcopy(row)))
        self.assertEqual(row['emails'],['sales@example.com'])
        self.assertTrue(any(s.get('emails') for s in saved))
        calls=[]
        cp.prepare_contacts(row,fetch=lambda u:calls.append(u) or '<p>public</p>')
        self.assertEqual(calls,['https://example.com/contacts'])
        self.assertTrue(row['contact_preparation']['complete'])

    def test_locked_contact_fields_and_explicit_social_retry(self):
        import contact_preparation as cp
        row=dict(site='https://example.com',emails=['manual@example.com'],locked_fields=['emails'],telegram=['https://t.me/testcompany'])
        def fetch(url):
            if 't.me' in url:raise m.p.Unavailable('TESTONLY')
            return '<a href="mailto:auto@example.com">Mail</a>'
        cp.prepare_contacts(row,fetch=fetch)
        self.assertEqual(row['emails'],['manual@example.com'])
        calls=[]
        cp.prepare_contacts(row,fetch=lambda u:calls.append(u) or '<p>public</p>',retry_unavailable=True)
        self.assertEqual(calls,['https://t.me/testcompany'])
        self.assertTrue(row['contact_preparation']['complete'])

    def test_unavailable_stays_explicit_and_retries_only_when_requested(self):
        import contact_preparation as cp
        row=dict(key='org:1',site='https://example.com',phones=['7'],emails=[],telegram=[],vk=[],whatsapp=[],evidence=[])
        def fail(u):raise m.p.Unavailable('TESTONLY')
        cp.prepare_contacts(row,fetch=fail)
        self.assertFalse(row['contact_preparation']['complete'])
        self.assertEqual(row['contact_preparation']['sources']['https://example.com']['status'],'unavailable')
        cp.prepare_contacts(row,fetch=lambda u:self.fail('implicit retry'))
        cp.prepare_contacts(row,fetch=lambda u:'<p>public</p>',retry_unavailable=True)
        self.assertTrue(row['contact_preparation']['complete'])

class ParserFailureRegression(unittest.TestCase):
    def test_real_contacts_shell_is_unavailable_without_success_proof(self):
        import contact_preparation as cp
        from unittest.mock import patch
        url='https://www.cdek.ru/'
        row=dict(site=url)
        shell='<html><head><title>CDEK</title></head><body><div id="app"></div><script>bootstrap()</script></body></html>'
        real_contacts=m.p.contacts
        with patch.object(m.p,'contacts',wraps=real_contacts) as contacts:
            cp.prepare_contacts(row,fetch=lambda _:shell)
        self.assertEqual(contacts.call_count,1)
        state=row['contact_preparation'];source=state['sources'][url]
        self.assertEqual(source['status'],'unavailable')
        self.assertIn('пустая оболочка',source['history'][-1]['error'])
        self.assertFalse(any(h['status']=='ok' for h in source['history']))
        self.assertFalse(any(e.get('kind')=='public_contact_preparation' for e in row['evidence']))
        self.assertFalse(state['complete'])
        self.assertEqual(row['emails'],[])
        cp.prepare_contacts(row,fetch=lambda _:self.fail('implicit retry'))
        cp.prepare_contacts(row,fetch=lambda _:'<a href="mailto:test@example.com">Mail</a>',retry_unavailable=True)
        self.assertTrue(state['complete'])

    def test_ten_continue_after_real_contacts_shell_and_bad_saved_schema(self):
        import tempfile
        from pathlib import Path
        import server
        with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch',prefix='TESTONLY-parser-failure-') as temp:
            store=server.Store(Path(temp));manager=server.Manager(store)
            try:
                job=store.create(dict(kind='maps',settings=dict(query='TESTONLY',city='Москва',limit=10)))
                rows=[dict(key='org:'+str(n),site='https://example.com/'+str(n)) for n in range(10)]
                rows[1]['contact_preparation']={'version':999}
                original=store.update(job['id'],dict(status='completed',results=rows,checkpoint={'TESTONLY':'unchanged'},progress={'prepared':1},errors=[{'error':'historical'}]))
                payload=dict(expected_keys=[r['key'] for r in rows],expected_sha256=server.dgis_manual_fingerprint(original,None),retry_unavailable=False)
                calls=[]
                def fetch(url):
                    calls.append(url)
                    if url.endswith('/0'):return '<html><body><div id="app"></div></body></html>'
                    return '<a href="mailto:test@example.com">Mail</a>'
                result=manager.repair_contacts(job['id'],payload,fetch=fetch)
                saved=store.get(job['id'])
                self.assertEqual(saved['contact_recovery']['processed'],10)
                self.assertEqual(saved['contact_recovery']['complete'],8)
                self.assertEqual(saved['status'],'partial')
                self.assertIn('https://example.com/9',calls)
                self.assertIn('Unsupported',saved['results'][1]['contact_preparation']['error'])
                self.assertFalse(saved['results'][1]['contact_preparation']['complete'])
                for field in ('settings','progress','errors'):
                    self.assertEqual(result[field],original[field])
                self.assertEqual(store.get_checkpoint(job['id']),{'TESTONLY':'unchanged'})
            finally:manager.close();store.close()

class RepairFailureBoundaries(unittest.TestCase):
    def test_unexpected_parser_error_is_reraised_and_stopped_cancels(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import server
        for error in (RuntimeError('TESTONLY programming bug'),m.p.Stopped('TESTONLY cancelled')):
            with self.subTest(error=type(error).__name__):
                with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch',prefix='TESTONLY-boundaries-') as temp:
                    store=server.Store(Path(temp));manager=server.Manager(store)
                    try:
                        job=store.create(dict(kind='maps',settings=dict(query='TESTONLY',city='Москва',limit=10)))
                        rows=[dict(key='org:'+str(n),site='https://example.com/'+str(n)) for n in range(10)]
                        original=store.update(job['id'],dict(status='completed',results=rows))
                        payload=dict(expected_keys=[r['key'] for r in rows],expected_sha256=server.dgis_manual_fingerprint(original,None),retry_unavailable=False)
                        calls=[]
                        with patch.object(m.p,'contacts',side_effect=error):
                            if isinstance(error,m.p.Stopped):
                                result=manager.repair_contacts(job['id'],payload,fetch=lambda u:calls.append(u) or '<p>Public</p>')
                                self.assertEqual(result['status'],'cancelled')
                            else:
                                with self.assertRaisesRegex(RuntimeError,'programming bug'):
                                    manager.repair_contacts(job['id'],payload,fetch=lambda u:calls.append(u) or '<p>Public</p>')
                        saved=store.get(job['id'])
                        self.assertEqual(saved['contact_recovery']['processed'],0)
                        self.assertEqual(len(calls),1)
                        self.assertEqual(saved['results'][0]['contact_preparation']['sources'][rows[0]['site']]['status'],'pending')
                        self.assertNotIn(job['id'],manager._workers)
                    finally:manager.close();store.close()

class RepairClient(unittest.TestCase):
    def test_client_dry_run_exact_snapshot_and_execute_readback(self):
        import tempfile,json
        from pathlib import Path
        import repair_current_contacts as tool
        job=dict(id=tool.TARGET,kind='maps',status='completed',settings={'limit':10},progress={'prepared':1},errors=[],results=[{'key':'org:'+str(n)} for n in range(10)])
        calls=[]
        after=copy.deepcopy(job)
        def request(path,payload=None):
            calls.append((path,payload))
            if payload is not None:
                after['contact_recovery']={'processed':10,'complete':10,'status':'completed'}
                return copy.deepcopy(after)
            return copy.deepcopy(after)
        with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch',prefix='TESTONLY-client-') as temp:
            snapshot=Path(temp)/'job.json';snapshot.write_text(json.dumps(job),encoding='utf8')
            dry=tool.run('http://127.0.0.1:8766',snapshot,request=request)
            self.assertTrue(dry['dry_run']);self.assertEqual(len(calls),1)
            result=tool.run('http://127.0.0.1:8766',snapshot,execute=True,request=request)
            self.assertEqual(result['contact_recovery']['complete'],10)
            self.assertEqual(sum(payload is not None for _,payload in calls),1)
            with self.assertRaises(ValueError):tool.run('http://example.com',snapshot,request=request)

class RepairManager(unittest.TestCase):
    def test_exact_ten_no_discovery_preserves_checkpoint_settings_counters_and_overlays(self):
        import tempfile
        from pathlib import Path
        import server
        with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch',prefix='TESTONLY-repair-') as temp:
            store=server.Store(Path(temp));manager=server.Manager(store)
            try:
                job=store.create(dict(kind='maps',settings=dict(query='TESTONLY',city='Москва',limit=10)))
                rows=[dict(key='org:'+str(n),site='https://example.com/'+str(n),phones=['7'],emails=[],telegram=[],vk=[],whatsapp=[],evidence=[{'kind':'public_contacts_unavailable'}],manual_lock=True,optout=True) for n in range(10)]
                original=store.update(job['id'],dict(status='completed',results=rows,checkpoint={'TESTONLY':'untouched'},progress={'prepared':1,'fetched':45},errors=[{'error':'historical'}]))
                payload=dict(expected_keys=[r['key'] for r in rows],expected_sha256=server.dgis_manual_fingerprint(original,None),retry_unavailable=False)
                calls=[]
                blocker=store.create(dict(kind='maps',settings=dict(query='TESTONLY busy',city='Москва',limit=1)))
                with self.assertRaises(server.Conflict):manager.repair_contacts(job['id'],payload,fetch=lambda u:self.fail('busy fetch '+u))
                store.update(blocker['id'],{'status':'cancelled'})
                def fetch(url):
                    calls.append(url)
                    if url.endswith('/0'):raise m.p.Unavailable('TESTONLY')
                    return '<a href="mailto:business@example.com">Mail</a>'
                result=manager.repair_contacts(job['id'],payload,fetch=fetch)
                self.assertEqual(len(calls),10)
                self.assertEqual(result['status'],'partial')
                self.assertEqual(result['contact_recovery']['processed'],10)
                self.assertEqual(result['contact_recovery']['complete'],9)
                self.assertEqual(store.get_checkpoint(job['id']),{'TESTONLY':'untouched'})
                self.assertEqual(result['settings'],original['settings'])
                self.assertEqual(result['progress'],original['progress'])
                self.assertEqual(result['errors'],original['errors'])
                self.assertTrue(all(r['manual_lock'] and r['optout'] for r in result['results']))
                with self.assertRaises(server.Conflict):manager.resume(job['id'])
                # A stale snapshot or identity mismatch refuses before any I/O.
                with self.assertRaises(server.Conflict):manager.repair_contacts(job['id'],payload,fetch=lambda u:self.fail(u))
            finally:manager.close();store.close()

if __name__=='__main__':unittest.main()
