import copy
import tempfile
import unittest
from pathlib import Path


class OverlayTests(unittest.TestCase):
    def test_absent_read_does_not_create_files(self):
        from social_contact_overlay import SocialContactOverlay, apply_saved_social_contacts
        with tempfile.TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch') as tmp:
            root = Path(tmp)/'absent'
            facts = {'telegram':['https://t.me/company']}
            self.assertEqual(apply_saved_social_contacts(facts, root), facts)
            self.assertIsNone(SocialContactOverlay(root/'social-contact-enrichment.sqlite3').get(facts['telegram'][0]))
            self.assertFalse(root.exists())

    def test_canonical_overlay_is_additive_isolated_and_repeatable(self):
        from social_contact_overlay import SocialContactOverlay
        from social_contact_types import typed_contacts
        with tempfile.TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch') as tmp:
            overlay = SocialContactOverlay(Path(tmp)/'overlay.sqlite3')
            original = 'https://vk.com/shop_alias'
            redirected = 'https://vk.ru/shop_alias'
            patch = {'social_contact_types':{redirected:'vk_community'},
                     'public_contact_details':[{'channel':'email','url':'mailto:shop@example.org','label':'Точный <label>','source_url':original}],
                     'emails':['shop@example.org'], 'name':'Unrelated name', 'aliases':['Unrelated'], 'status':'blocked'}
            overlay.put(original, patch)
            self.assertEqual(overlay.get(redirected)['exact_url'], original)
            self.assertEqual(overlay.get(original)['status'], 'checked')
            facts = {'name':'Original', 'vk':[original], 'emails':['old@example.org'], 'status':'new'}
            saved = copy.deepcopy(facts)
            result = overlay.apply(facts)
            self.assertEqual(facts, saved)
            self.assertEqual(result['emails'], ['old@example.org','shop@example.org'])
            self.assertEqual(result['name'], 'Original')
            self.assertEqual(result['status'], 'new')
            self.assertNotIn('aliases', result)
            self.assertEqual(result['vk'], [original])
            self.assertEqual(typed_contacts(result)['vk_community'], [original])
            self.assertEqual(result['public_contact_details'][0]['label'], 'Точный <label>')
            self.assertEqual(overlay.apply(result), result)
            self.assertEqual(overlay.apply({'vk':['https://vk.com/other_shop']}), {'vk':['https://vk.com/other_shop']})

    def test_unknown_upgrade_locks_explicit_types_and_conflicts(self):
        from social_contact_overlay import SocialContactOverlay
        from social_contact_types import typed_contacts
        with tempfile.TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch') as tmp:
            overlay = SocialContactOverlay(Path(tmp)/'overlay.sqlite3')
            url = 'https://t.me/company'
            overlay.put(url, {'social_contact_types':{url:'telegram_channel'}})
            base = {'telegram':[url], 'social_contact_types':{url:'unknown'}}
            self.assertEqual(overlay.apply(base)['social_contact_types'][url], 'telegram_channel')
            for locks in ({'social_contact_type_locks':{url:True}}, {'locked_fields':['social_contact_types']},
                          {'social_contact_types_source':{url:'manual'}}):
                self.assertEqual(overlay.apply(base|locks)['social_contact_types'][url], 'unknown')
            explicit = base|{'social_contact_types':{url:'telegram_group'}}
            self.assertEqual(overlay.apply(explicit)['social_contact_types'][url], 'telegram_group')
            overlay.put(url, {'social_contact_types':{url:'telegram_channel', 'https://telegram.me/company':'telegram'}})
            self.assertEqual(typed_contacts(overlay.apply(base))['telegram'], [])
            self.assertEqual(overlay.apply(base)['social_contact_types'][url], 'unknown')
            overlay.put(url, {'social_contact_types':{'https://t.me/unrelated':'telegram'}})
            self.assertEqual(overlay.apply(base), base)

    def test_job_and_crm_projections_leave_saved_history_and_edits_raw(self):
        import json
        import sqlite3
        import threading
        from contextlib import closing
        from social_contact_overlay import SocialContactOverlay
        from lead_workspace import LeadWorkspace
        import server
        with tempfile.TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch') as tmp:
            root = Path(tmp)
            url = 'https://t.me/company'
            facts = {'key':'point', 'name':'Company', 'telegram':[url], 'social_contact_types':{url:'unknown'}}
            job = {'id':'a'*32, 'kind':'maps', 'created_at':'2026-11-01T00:00:00Z', 'status':'completed', 'results':[facts], 'settings':{}}
            SocialContactOverlay(root/'social-contact-enrichment.sqlite3').put(url, {'social_contact_types':{url:'telegram_channel'}, 'emails':['new@example.org']})
            store = server.Store.__new__(server.Store)
            store.path = root
            store.lock = threading.RLock()
            with closing(sqlite3.connect(root/'workspace.sqlite3')) as db:
                store.db = db
                db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY, data TEXT NOT NULL)')
                db.execute('INSERT INTO jobs VALUES(?,?)', (job['id'], json.dumps(job)))
                db.commit()
                raw = db.execute('SELECT data FROM jobs').fetchone()[0]
                projected = server.public_job_projection(store.get(job['id']), root)
                self.assertEqual(projected['results'][0]['emails'], ['new@example.org'])
                self.assertEqual(projected['status'], 'completed')
                self.assertEqual(store.get(job['id']), job)
                self.assertEqual(db.execute('SELECT data FROM jobs').fetchone()[0], raw)
            repo = LeadWorkspace(root/'lead-workspace.sqlite3')
            lead_id = repo.import_selected(job, ['point'])[0]
            with repo.connection() as db:
                raw = db.execute('SELECT facts FROM workspace_occurrences').fetchone()[0]
            self.assertEqual(repo.get(lead_id)['facts']['emails'], ['new@example.org'])
            self.assertEqual(len(repo.list({'channels':'telegram_channel'})), 1)
            self.assertEqual(repo.list({'channels':'telegram'}), [])
            repo.update(lead_id, 1, {'status':'blocked', 'notes':'Opt out'})
            self.assertEqual(repo.get(lead_id)['status'], 'blocked')
            self.assertEqual(repo.list({'channels':'telegram_channel'})[0]['status'], 'blocked')
            with repo.connection() as db:
                self.assertEqual(db.execute('SELECT facts FROM workspace_occurrences').fetchone()[0], raw)
                self.assertEqual([r[0] for r in db.execute('SELECT action FROM workspace_audit')], ['import','update'])
            source = Path(server.__file__).read_text(encoding='utf-8')
            self.assertIn('[public_job_projection(job,store.path) for job in store.jobs()]', source)
            self.assertIn('export_job(public_job_projection(store.get(match[1]),store.path),match[2])', source)
            self.assertIn('self.reply(200,public_job_projection(store.get(match[1]),store.path))', source)

    def test_new_endpoint_types_and_field_locks_do_not_import_unrelated_proof(self):
        from social_contact_overlay import SocialContactOverlay
        from social_contact_types import typed_contacts
        with tempfile.TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch') as tmp:
            overlay = SocialContactOverlay(Path(tmp)/'overlay.sqlite3')
            vk = 'https://vk.com/shop_alias'
            tg = 'https://t.me/shop_contact'
            overlay.put(vk, {'telegram':[tg], 'emails':['new@example.org'],
                             'social_contact_types':{tg:'telegram', 'https://t.me/another_person':'telegram', vk:'vk_community'}})
            facts = {'vk':[vk], 'emails':['original@example.org'], 'locked_fields':['emails']}
            result = overlay.apply(facts)
            self.assertEqual(result['emails'], facts['emails'])
            self.assertEqual(typed_contacts(result)['telegram'], [tg])
            self.assertNotIn('https://t.me/another_person', result['social_contact_types'])
            # Canonical aliases with explicit disagreement are not silently repaired.
            alias = 'https://vk.ru/shop_alias'
            conflict = {'vk':[vk,alias], 'social_contact_types':{vk:'unknown',alias:'vk_community'}}
            projected = overlay.apply(conflict)['social_contact_types']
            self.assertEqual({key:projected[key] for key in conflict['social_contact_types']}, conflict['social_contact_types'])

    def test_shared_url_reaches_duplicate_companies_without_baking_occurrences(self):
        from lead_workspace import LeadWorkspace
        from social_contact_overlay import SocialContactOverlay
        from social_contact_types import typed_contacts
        with tempfile.TemporaryDirectory(dir=Path.home()/'AppData/Local/hermes/cache/scratch') as tmp:
            root = Path(tmp)
            url = 'https://t.me/shared_company'
            repo = LeadWorkspace(root/'lead-workspace.sqlite3')
            ids = []
            for index, kind in enumerate(('maps','google_maps','dgis')):
                job = {'id':str(index)*32, 'kind':kind, 'created_at':'2026-11-01T00:00:00Z',
                       'results':[{'key':'point', 'name':'Original '+kind, 'telegram':[url]}]}
                ids.extend(repo.import_selected(job, ['point']))
            overlay_path = root/'social-contact-enrichment.sqlite3'
            overlay = SocialContactOverlay(overlay_path)
            for recipient_type in ('telegram_group','telegram_bot','unknown','telegram_channel'):
                overlay.put(url, {'social_contact_types':{url:recipient_type}, 'emails':['public@example.org']})
                before = overlay_path.read_bytes()
                rows = repo.list()
                self.assertEqual(len(rows), 3)
                for row in rows:
                    self.assertEqual(row['facts']['emails'], ['public@example.org'])
                    self.assertTrue(row['facts']['name'].startswith('Original '))
                    self.assertEqual(typed_contacts(row['facts'])['telegram'], [])
                self.assertEqual(overlay_path.read_bytes(), before)
            self.assertEqual(len(repo.list({'channels':'telegram_channel'})), 3)
            self.assertEqual(len(ids), 3)
            with repo.connection() as db:
                self.assertTrue(all('public@example.org' not in r[0] for r in db.execute('SELECT facts FROM workspace_occurrences')))


if __name__ == '__main__': unittest.main()
