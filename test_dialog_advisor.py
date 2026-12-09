import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from dialog_advisor import suggest
from lead_workspace import LeadWorkspace


class DialogAdvisor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = LeadWorkspace(Path(tmp.name) / 'leads.db')
        self.thread = dict(id='thread', lead_id='lead', provider='telegram', messages=[
            dict(direction='incoming', text='Сколько стоит?', timestamp='2026-01-01'),
            dict(direction='outgoing', text='удалённое', deleted=True)])
        self.api = SimpleNamespace(repository=self.repo,threads=Mock())
        self.api.threads.read.return_value = self.thread
        self.provider = SimpleNamespace(model='test', base_url='http://localhost', owner_context='',
            draft=Mock(return_value=json.dumps({'topic':'Цена','text':'Обсудим объём работ?'})))

    def ask(self,n=0):
        return suggest(self.api,'lead',{'thread_id':'thread','variant':n},self.provider)

    def test_cache_and_variants_follow_context(self):
        self.assertFalse(self.ask()['cached'])
        self.assertTrue(self.ask()['cached'])
        self.assertFalse(self.ask(1)['cached'])
        self.assertTrue(self.ask(1)['cached'])
        self.assertEqual(self.provider.draft.call_count,2)
        self.assertNotIn('удалённое',str(self.provider.draft.call_args))
        self.thread['messages'][0]['text']='Как оплатить?'
        self.assertFalse(self.ask()['cached'])
        self.provider.owner_context='Новый профиль'
        self.assertFalse(self.ask()['cached'])

    def test_wrong_lead_and_empty_history_never_call_model(self):
        self.thread['lead_id']='other'
        with self.assertRaises(ValueError): self.ask()
        self.thread.update(lead_id='lead',messages=[])
        with self.assertRaises(ValueError): self.ask()
        self.provider.draft.assert_not_called()
