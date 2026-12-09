import json
import tempfile
import unittest
from pathlib import Path
from ai_settings_api import handle
from mailing_personalize_api import provider_from_settings


class OwnerProfile(unittest.TestCase):
    def test_profile_has_own_lifetime_and_only_goes_in_system_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ai-settings.json'
            route = '/api/mailings/owner-profile'
            profile = {'name':'Мария','activity':'Отзывы','experience':'5 лет','benefit':'Аудит','city':'Тула'}
            self.assertEqual(handle('POST',route,profile,path)[0],200)
            key = 'test-fixture-api-key'
            handle('POST','/api/mailings/ai-settings',{'api_key':key},path)
            provider = provider_from_settings(path,env={})
            for instruction in ('','Помоги ответить'):
                messages = provider._payload('Факты',instruction)['messages']
                self.assertEqual(messages[0]['role'],'system')
                for value in profile.values(): self.assertIn(value,messages[0]['content'])
                self.assertNotIn(key,str(messages))
                self.assertEqual(messages[-1],{'role':'user','content':'Факты'})
            self.assertNotIn('Мария',str(handle('GET','/api/mailings/ai-settings',None,path)))
            handle('POST','/api/mailings/ai-settings',{'api_key':''},path)
            self.assertEqual(handle('GET',route,None,path)[1],profile)
            self.assertEqual(handle('POST',route,{**profile,'name':[]},path)[0],400)
            self.assertEqual(handle('GET',route,None,path)[1],profile)
