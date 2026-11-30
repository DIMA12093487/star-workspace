"""Typed contact integration: legacy checkpoints and shared source/CRM gates."""
import json
from pathlib import Path
import tempfile
import unittest

BASE={'city':'Москва','query':'Мебель'}

class TypedCheckpointTests(unittest.TestCase):
    def test_historical_hashes_unchanged(self):
        from search_checkpoint import settings_fingerprint
        fixtures=json.loads(Path('.hermes/plans/social-legacy-fingerprints.json').read_text())
        for case in fixtures:
            with self.subTest(settings=case['settings']):
                self.assertEqual(settings_fingerprint(case['settings']),case['fingerprint'])

    def test_v2_binds_each_new_gate_and_old_version(self):
        from search_checkpoint import settings_fingerprint
        base=dict(BASE,contact_filters_version=2)
        original=settings_fingerprint(base)
        for key,value in [('telegram_required',True),('telegram_channel_required',True),('vk_required',True),('vk_community_required',True),('message_match','all')]:
            with self.subTest(key=key):self.assertNotEqual(original,settings_fingerprint(dict(base,**{key:value})))
        self.assertNotEqual(original,settings_fingerprint(dict(BASE,contact_filters_version=1)))

class TypedOtherSourceTests(unittest.TestCase):
    def test_dgis_personal_does_not_match_community(self):
        from maps_reader import validate_settings
        from dgis_reader import rejection
        facts={'address':'Москва','site':None,'phones':[], 'emails':[], 'telegram':[], 'whatsapp':[], 'vk':['https://vk.com/club123'], 'categories':['Мебель']}
        settings=validate_settings(dict(BASE,contact_filters_version=2,vk_required=True,rating_enabled=False,reviews_enabled=False,hide_networks=False,branches_enabled=False))
        self.assertEqual(rejection(facts,settings),'message_contacts_filter')
        self.assertIsNone(rejection(facts,dict(settings,vk_required=False,vk_community_required=True)))

    def test_crm_typed_filter_does_not_change_send_endpoints(self):
        from lead_workspace import channels
        raw={'telegram':['https://t.me/fixture_channel'],'vk':['https://vk.com/club123'], 'social_contact_types':{'https://t.me/fixture_channel':'telegram_channel'}}
        self.assertEqual(channels(raw)['telegram'],raw['telegram'])
        self.assertEqual(channels(raw)['vk'],raw['vk'])

    def test_crm_filters_separate_personal_channel_and_community(self):
        from lead_workspace import LeadWorkspace
        rows=[
            {'key':'org:personal','name':'TESTONLY personal','telegram':['https://t.me/fixture_personal'],'social_contact_types':{'https://t.me/fixture_personal':'telegram'},'vk':['https://vk.com/id123']},
            {'key':'org:channel','name':'TESTONLY channel','telegram':['https://t.me/fixture_channel'],'social_contact_types':{'https://t.me/fixture_channel':'telegram_channel'},'vk':['https://vk.com/club123']},
            {'key':'org:unknown','name':'TESTONLY unknown','telegram':['https://t.me/fixture_unknown'],'vk':['https://vk.com/fixture_unknown']},
        ]
        with tempfile.TemporaryDirectory() as folder:
            repo=LeadWorkspace(Path(folder)/'isolated.sqlite3')
            repo.import_selected({'id':'TESTONLY-social-types','kind':'maps','created_at':'2026-11-01T00:00:00+00:00','settings':BASE,'results':rows},[r['key'] for r in rows])
            cases={'telegram':['org:personal'],'telegram_channel':['org:channel'],'vk':['org:personal'],'vk_community':['org:channel']}
            for channel,keys in cases.items():
                with self.subTest(channel=channel):
                    self.assertEqual(sorted(r['facts']['key'] for r in repo.list({'channels':channel})),keys)
            self.assertEqual(len(repo.list({'channels':'telegram_channel,vk_community','channel_mode':'all'})),1)
            self.assertEqual(len(repo.list({'channels':'telegram,telegram_channel','channel_mode':'any'})),2)
            self.assertEqual(len(repo.list()),3)

    def test_export_preserves_types_and_new_filters(self):
        from exports import _snapshot
        row={'key':'TESTONLY','telegram':['https://t.me/fixture_channel'],'vk':['https://vk.com/club123'],'social_contact_types':{'https://t.me/fixture_channel':'telegram_channel','https://vk.com/club123':'vk_community','https://evil.test/secret':'telegram'}}
        result=_snapshot({'results':[row],'settings':dict(BASE,contact_filters_version=2,telegram_channel_required=True,vk_community_required=True)})
        self.assertTrue(result['settings']['telegram_channel_required'])
        self.assertTrue(result['settings']['vk_community_required'])
        self.assertEqual(result['results'][0]['social_contact_types'],{'https://t.me/fixture_channel':'telegram_channel','https://vk.com/club123':'vk_community'})
        self.assertEqual(result['results'][0]['telegram'],row['telegram'])

if __name__=='__main__': unittest.main()
