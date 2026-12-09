import tempfile
import unittest
from pathlib import Path
from ai_settings_api import handle as profile_api
from mailing_settings_api import status, save
from offer_apply_api import apply_template
from offer_slots import render_template


class SlotCatalog(unittest.TestCase):
    def test_all_documented_slots_render_and_owner_fields_are_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mailing-settings.json'
            profile_api('POST','/api/mailings/owner-profile',
                        dict(name='Ольга',city='Тверь',experience='8 лет',activity='А',benefit='Б'),path)
            for slot in status(path)['slots']:
                self.assertNotIn('[',render_template('['+slot['example']+']',{}))
            self.assertEqual(render_template('[другой]',{}),'[другой]')
            save(path,templates=[dict(id='t',title='Тест',text='[ниша] / [город] / [точек] / [меня_имя] / [меня_город] / [меня_опыт] / [лучшей]')])
            row = dict(key='a',name='Кафе',categories=['Кофейня'],city='Тула',address='ул. Мира, 2',rating=3.5,
                       branch_evidence=[dict(org_id='other',address='ул. Мира, 3',rating=4.8)])
            result = apply_template(dict(template_id='t',job_id='job',key='a'),path,
                                    resolver=lambda job:dict(id=job,results=[row]))
            self.assertEqual(result['text'],'Кофейня / Тула / 2 / Ольга / Тверь / 8 лет / ул. Мира, 3 — 4.8')
