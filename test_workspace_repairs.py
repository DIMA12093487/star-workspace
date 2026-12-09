import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from ai_settings_api import handle as ai
from lead_workspace import LeadWorkspace
from mailing_personalize_api import personalize_selection
from mailing_settings_api import save
from offer_apply_api import apply_template


class WorkspaceRepairs(unittest.TestCase):
    def test_template_resolves_manual_uuid_and_rejects_other_point(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            repo=LeadWorkspace(path/'leads.db')
            lead=repo.create_manual(dict(name='Кофейня',channels={}),allow_no_channels=True)
            settings=path/'settings.json'
            save(settings,templates=[dict(id='t',title='Тест',text='[название]')])
            body=dict(template_id='t',job_id='manual:'+lead['id'],key=lead['point_key'])
            self.assertEqual(apply_template(body,settings,lead_db=repo.path)['text'],'Кофейня')
            with self.assertRaises(ValueError):
                apply_template(dict(body,key='other'),settings,lead_db=repo.path)

    def test_saved_rating_and_review_count_reach_offer(self):
        provider=Mock()
        provider.draft.return_value='Тестовое предложение.'
        row=dict(key='a',name='Кафе',rating=3.9,reviews=28)
        personalize_selection([dict(job_id='job',key='a')],lambda k:dict(id=k,created_at='2026',results=[row]),provider=provider)
        self.assertIn('3.9 при 28',provider.draft.call_args.args[0])

    def test_missing_key_field_does_not_clear_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'ai-settings.json'
            url='/api/mailings/ai-settings'
            ai('POST',url,{'api_key':'key-fixture-123456'},path)
            self.assertEqual(ai('POST',url,{},path)[0],400)
            self.assertTrue(ai('GET',url,None,path)[1]['configured'])
