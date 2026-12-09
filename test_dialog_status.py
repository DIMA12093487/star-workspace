import tempfile
import unittest
from pathlib import Path
from lead_workspace import LeadWorkspace
from lead_workspace_http import LeadWorkspaceAPI
from messages_workspace_http import MessagesWorkspaceAPI
from lead_catalog import listing


class DialogStatus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = LeadWorkspace(Path(tmp.name) / 'leads.db')
        self.api = MessagesWorkspaceAPI(LeadWorkspaceAPI(self.repo, lambda k: None), lambda: [])

    def test_status_shared_with_catalog_and_revision_checked(self):
        lead = self.repo.create_manual({'name':'Тест', 'channels':{'telegram':['@example_test']}})
        path = '/api/messages/contacts/' + lead['id']
        for i, status in enumerate(('replied','interested','declined','paid','new'), 1):
            payload = {'revision':i,'changes':{'status':status}}
            self.assertEqual(self.api.handle('PATCH',path,payload)[0],200)
            self.assertEqual(listing(self.api.workspace)[0]['status'],status)
            self.assertEqual(self.api.handle('PATCH',path,payload)[0],409)

    def test_history_only_becomes_one_local_lead(self):
        row = {'id':'history:abc','facts':{'name':'@example_test','telegram':['@example_test']}}
        lead = self.repo.import_dialog(row)
        self.assertEqual(self.repo.import_dialog(row),lead)
        self.assertEqual(self.repo.get(lead)['facts']['telegram'],['@example_test'])
        self.assertEqual(len(self.repo.list()),1)
