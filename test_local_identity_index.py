"""Offline identity-index acceptance tests; isolated SQLite only."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import server


class LocalIdentityIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = server.Store(self.tmp.name)
        self.addCleanup(lambda: self.store and self.store.close())

    def seed(self, results):
        job = self.store.create({'kind': 'maps', 'settings': {'query': 'TESTONLY', 'city': 'Москва'}})
        self.store.update(job['id'], {'status': 'completed', 'results': results})
        return job['id']

    def known(self, current='none'):
        return server.Manager(self.store).search_known(current)

    def test_durable_index_without_history_scan(self):
        jid = self.seed([{'key': 'org:101', 'name': 'Old', 'chain_id': '777', 'excluded': True}])
        before = self.store.jobs()
        self.store.close(); self.store = server.Store(self.tmp.name)
        with patch.object(self.store, 'jobs', side_effect=AssertionError('history scan')):
            known = self.known()
            self.assertIn('org:101', known)
            self.assertIn('chain:777', known)
            self.assertEqual(self.known(jid), set())
        self.assertEqual(self.store.jobs(), before)

    def test_legacy_schema_migrates_once_without_changing_snapshots(self):
        jid = self.seed([{'key': 'org:101', 'name': 'Old', 'chain_id': 777}])
        self.store.import_leads({'job_id': jid, 'keys': ['org:101']})
        jobs, leads = self.store.jobs(), self.store.leads()
        self.store.close(); self.store = None
        db = sqlite3.connect(Path(self.tmp.name) / 'workspace.sqlite3')
        for trigger in ('insert', 'update', 'delete'):
            db.execute('DROP TRIGGER local_identity_dirty_' + trigger)
        for table in ('local_accepted_identities', 'local_identity_jobs', 'local_identity_meta'):
            db.execute('DROP TABLE ' + table)
        db.commit(); db.close()
        self.store = server.Store(self.tmp.name)
        self.assertIn('chain:777', self.known())
        self.assertEqual(self.store.jobs(), jobs)
        self.assertEqual(self.store.leads(), leads)
        self.store.close(); self.store = None
        with patch('local_identity_index.LocalIdentityIndex.replace', side_effect=AssertionError('remigration')):
            self.store = server.Store(self.tmp.name)
        self.assertEqual(self.store.jobs(), jobs)

    def test_shared_identity_ownership_survives_current_job_exclusion(self):
        first = self.seed([{'key': 'org:101', 'name': 'Old name', 'chain_id': '777'}])
        second = self.seed([{'key': 'org:101', 'name': 'Renamed', 'chain_id': '777'}])
        self.assertIn('org:101', self.known(second))
        self.assertIn('chain:777', self.known(second))
        self.store.update(first, {'results': []})
        self.assertNotIn('org:101', self.known(second))
        self.assertIn('org:101', self.known(first))
        rows = self.store.db.execute("SELECT identity,job_id FROM local_accepted_identities WHERE identity='org:101'").fetchall()
        self.assertEqual(rows, [('org:101', second)])

    def test_failed_migration_rolls_back_schema(self):
        self.seed([{'key': 'org:101'}])
        self.store.close(); self.store = None
        db = sqlite3.connect(Path(self.tmp.name) / 'workspace.sqlite3')
        for action in ('insert', 'update', 'delete'):
            db.execute('DROP TRIGGER local_identity_dirty_' + action)
        for table in ('local_accepted_identities', 'local_identity_jobs', 'local_identity_meta'):
            db.execute('DROP TABLE ' + table)
        db.commit(); db.close()
        with patch('local_identity_index.LocalIdentityIndex.replace', side_effect=RuntimeError('TESTONLY migration failure')):
            with self.assertRaises(RuntimeError):
                server.Store(self.tmp.name)
        db = sqlite3.connect(Path(self.tmp.name) / 'workspace.sqlite3')
        try:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'local_%'").fetchall(), [])
        finally:
            db.close()
        self.store = server.Store(self.tmp.name)
        self.assertIn('org:101', self.known())

    def test_rejected_and_discovered_are_not_global_but_excluded_accepted_are(self):
        jid = self.seed([{'key': 'org:101', 'name': 'Accepted', 'excluded': True}])
        self.store.update(jid, {'summary': {'rejected_samples': [{'key': 'org:102'}]}, 'discovered_ids': ['org:103']})
        self.assertIn('org:101', self.known())
        self.assertNotIn('org:102', self.known())
        self.assertNotIn('org:103', self.known())

    def test_malformed_update_persists_but_dedup_fails_closed(self):
        jid = self.seed([{'key': 'org:101'}])
        for bad in ({'malformed': True}, [42], [{'key': ['bad']}], [{'chain_id': []}]):
            with self.subTest(bad=bad):
                self.store.update(jid, {'results': bad})
                self.assertEqual(self.store.get(jid)['results'], bad)
                with self.assertRaises(server.m.p.Unavailable):
                    self.known()
                self.assertEqual(self.known(jid), set())

    def test_transaction_failure_rolls_back_history_and_index(self):
        jid = self.seed([{'key': 'org:101'}])
        before, known = self.store.get(jid), self.known()
        with self.store.db:
            self.store.db.execute("CREATE TRIGGER test_index_abort BEFORE INSERT ON local_accepted_identities WHEN NEW.identity='org:102' BEGIN SELECT RAISE(ABORT,'TESTONLY'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.update(jid, {'results': [{'key': 'org:102'}]})
        self.assertEqual(self.store.get(jid), before)
        self.assertEqual(self.known(), known)

    def test_corruption_and_incomplete_marker_fail_closed(self):
        jid = self.seed([{'key': 'org:101', 'name': 'Old'}])
        for sql in (
            "DELETE FROM local_accepted_identities WHERE identity='org:101'",
            "UPDATE local_accepted_identities SET identity='org:999' WHERE identity='org:101'",
            "DELETE FROM local_identity_jobs",
            "DELETE FROM local_identity_meta",
            "UPDATE jobs SET data=data",
        ):
            with self.subTest(sql=sql):
                self.store.db.execute('SAVEPOINT corrupt')
                self.store.db.execute(sql)
                with self.assertRaises(server.m.p.Unavailable):
                    self.known()
                self.store.db.execute('ROLLBACK TO corrupt')
                self.store.db.execute('RELEASE corrupt')
        self.assertIn('org:101', self.known())


if __name__ == '__main__':
    unittest.main()
