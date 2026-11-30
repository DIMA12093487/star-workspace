from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from lead_catalog import edit_card, catalog_edits, edit_subject
from lead_workspace import LeadWorkspace


class ManualCatalogKey(unittest.TestCase):
    def test_vk_on_legacy_manual_point_with_separate_key(self):
        with TemporaryDirectory() as tmp:
            repo = LeadWorkspace(Path(tmp) / 'test.sqlite3')
            lead = repo.create_manual({'name': 'Test only', 'channels': {'vk': ['https://vk.ru/testprofile']}})
            ident = lead['id']
            key = 'manual:test-only'
            with repo.connection() as db:
                db.execute('UPDATE workspace_leads SET point_key=? WHERE id=?', (key, ident))
            api = SimpleNamespace(repository=repo)
            body = dict(job_id='manual:'+ident, key=key, revision=0, changes={'vk':['https://vk.ru/newtestprofile']})
            result = edit_card(api, body)
            self.assertEqual(catalog_edits(repo)[edit_subject('manual', key)], result)
            self.assertEqual(result['fields']['vk'], ['https://vk.ru/newtestprofile'])
            with self.assertRaises(KeyError):
                edit_card(api, dict(body, key='another-point'))
