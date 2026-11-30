"""Isolated presentation and contact/date regression tests; no real providers."""
import tempfile
import unittest
from pathlib import Path
from lead_workspace import LeadWorkspace
from test_workspace_unified_shell import UnifiedWorkspaceShell

class SearchPresentation(unittest.TestCase):
    def test_contacts_alias_and_local_search_day_before_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'test.sqlite')
            first={'id':'first','kind':'maps','created_at':'2026-11-08T22:30:00Z','settings':{},'results':[{'key':'x','name':'TESTONLY','contact_name':'Анна','category':'Мебель; Кухни','emails':['hello@example.test'],'phones':['+79991234567'],'telegram':['https://t.me/testonly'],'whatsapp':['https://wa.me/79991234567']}]}
            ident=repo.import_selected(first,['x'])[0]
            for q in ('Анна','Кухни','hello@','+7999','t.me/testonly','wa.me/'):
                self.assertEqual([r['id'] for r in repo.list({'q':q})],[ident],q)
            later={**first,'id':'later','created_at':'2026-11-10T10:00:00Z','results':[{'key':'x','name':'Later'}]}
            repo.import_selected(later,['x'])
            rows=repo.list({'date_from':'2026-11-09','date_to':'2026-11-09','utc_offset_minutes':'180'})
            self.assertEqual([r['id'] for r in rows],[ident])
            self.assertEqual(rows[0]['facts']['name'],'TESTONLY')
            self.assertEqual(rows[0]['search_date'],first['created_at'])
            self.assertEqual(repo.list({'date_from':'2026-11-09','date_to':'2026-11-09'}),[])
            for bad in ('1441','-1441','1.5','oops'):
                with self.assertRaises(ValueError):repo.list({'utc_offset_minutes':bad})

class IntegratedPresentation(UnifiedWorkspaceShell):
    def test_focused_human_readable_workspace(self):
        ctx=self.context();p=ctx.new_page()
        try:
            p.goto(self.base+'/#/leads');p.locator('.lw-row').wait_for()
            self.assertEqual(p.locator('.lw-table-head').inner_text().splitlines(),['Компания / ниша','Статус','Приоритет','Ответ','Дата поиска'])
            p.locator('.lw-row').click();p.locator('[data-field=notes]').wait_for()
            self.assertFalse(p.locator('.lw-filters').is_visible())
            self.assertFalse(p.locator('.lw-toolbar').is_visible())
            text=p.locator('.lw-inspector').inner_text()
            for raw in ('[]','google:42','emails','reviews','source','[\n'):
                self.assertNotIn(raw,text)
            for label in ('Мебель','Отзывы','12','Google Карты'):
                self.assertIn(label,text)
            self.assertEqual(p.locator('.lw-inspector pre').count(),0)
            box=p.locator('.lw-layout').bounding_box();self.assertLessEqual(box['y']+box['height'],960)
            p.screenshot(path=str(Path(__file__).parent/'scratch/workspace-polished-1440.png'),full_page=True)
            p.keyboard.press('Escape');self.assertTrue(p.locator('.lw-filters').is_visible())
            p.set_viewport_size({'width':390,'height':960});p.locator('.lw-row').click()
            p.locator('[data-field=notes]').wait_for(state='attached')
            self.assertFalse(p.locator('.lw-inspector').is_visible())
            mobile_box=p.locator('.lw-layout').bounding_box()
            self.assertGreaterEqual(mobile_box['y'],0)
            self.assertLessEqual(p.evaluate('document.documentElement.scrollHeight'),980)
            self.assertLessEqual(mobile_box['y']+mobile_box['height'],960)
            p.screenshot(path=str(Path(__file__).parent/'scratch/workspace-polished-chat-390.png'),full_page=True)
            p.get_by_role('button',name='О компании',exact=True).click()
            self.assertTrue(p.locator('.lw-inspector').is_visible())
            self.assertLessEqual(p.evaluate('document.documentElement.scrollWidth'),390)
            p.screenshot(path=str(Path(__file__).parent/'scratch/workspace-polished-390.png'),full_page=True)
        finally:ctx.close()

if __name__=='__main__':unittest.main()
