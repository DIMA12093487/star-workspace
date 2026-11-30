"""Selection/search/niche acceptance on an isolated server, never production DB."""
import unittest
from playwright.sync_api import expect
import test_mailings_cleanup_browser as harness
harness.STAGE=harness.ROOT/'.staging/mailings-selection/web'

class MailingSelection(unittest.TestCase):
    setUp=harness.MailingsCleanup.setUp
    stop_server=harness.MailingsCleanup.stop_server
    open=harness.MailingsCleanup.open

    def test_select_all_filtered_and_partial_toggle(self):
        p=self.open()
        toggle=p.locator('[data-action="select-all-companies"]')
        expect(toggle).to_have_count(1)
        toggle.click()
        self.assertEqual(p.locator('.mw-select:checked').count(),5)
        p.locator('.mw-select').first.uncheck()
        expect(toggle).to_have_text('Выбрать все')
        toggle.click();self.assertEqual(p.locator('.mw-select:checked').count(),5)
        toggle.click();self.assertEqual(p.locator('.mw-select:checked').count(),0)
        p.locator('[name="source"]').select_option('google');expect(p.locator('.lw-row')).to_have_count(1)
        toggle.click();self.assertEqual(p.locator('.mw-select:checked').count(),1)
        p.reload();expect(p.locator('.mw-select:checked')).to_have_count(1)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_company_name_search_is_not_category_search(self):
        p=self.open();search=p.locator('[name="company_name"]')
        expect(search).to_have_count(1)
        p.locator('[data-action="select-all-companies"]').click()
        search.fill('альфа');expect(p.locator('.lw-row')).to_have_count(1)
        self.assertEqual(p.locator('.mw-select:checked').count(),1)
        expect(p.locator('.lw-row .lw-company>strong')).to_have_text('TESTONLY Альфа')
        search.fill('Мебель');expect(p.locator('.lw-row')).to_have_count(0)
        self.assertTrue(p.locator('[data-action="select-all-companies"]').is_disabled())
        search.fill('ГАММА');expect(p.locator('.lw-row')).to_have_count(1)
        p.reload();expect(search).to_have_value('ГАММА');expect(p.locator('.lw-row')).to_have_count(1)
        p.get_by_role('button',name='Сбросить фильтры',exact=True).click()
        expect(search).to_have_value('');expect(p.locator('.lw-row')).to_have_count(5)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_niche_tiles_counts_expand_and_or_selection(self):
        self.jobs[0]['results'][0]['category']='Клининговые услуги'
        self.jobs[0]['results'][1]['category']='Агентство недвижимости'
        self.jobs[1]['results'][1]['category']='Химчистка'
        for i in range(8):
            self.jobs[0]['results'].append(harness.point('org:extra'+str(i),'TESTONLY Extra '+str(i))|{'category':'Ниша '+str(i)})
        p=self.open();tiles=p.locator('.lw-niche-items .history-niche')
        expect(tiles).to_have_count(8)
        self.assertEqual(tiles.first.locator('.mw-niche-count').count(),1)
        expect(p.locator('[name="queries"]')).to_have_attribute('placeholder','Клиники, мебель или название…')
        p.get_by_role('button',name='Развернуть',exact=True).click();self.assertGreater(tiles.count(),8)
        p.locator('[data-niche="Клининговые услуги"]').click();expect(p.locator('.lw-row')).to_have_count(1)
        p.locator('[data-niche="Химчистка"]').click();expect(p.locator('.lw-row')).to_have_count(2)
        p.reload();expect(p.locator('.lw-row')).to_have_count(2)
        self.assertEqual(p.locator('.history-niche[aria-pressed="true"]').count(),2)
        for width in (1440,390,320):
            p.set_viewport_size({'width':width,'height':1100})
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            box=p.locator('.lw-niche-items').bounding_box()
            for tile in tiles.all():
                badge=tile.locator('.mw-niche-count').bounding_box()
                self.assertLessEqual(badge['x']+badge['width'],box['x']+box['width']+1)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_contacts_and_message_channels_are_separate(self):
        self.jobs[0]['results'][1]['emails']=[]
        self.jobs[0]['results'][1]['telegram']=[]
        self.jobs[0]['results'][1]['whatsapp']=[]
        p=self.open();contacts=p.locator('.mw-contact-filter');messages=p.locator('.lw-channel-filter')
        expect(contacts).to_have_count(1)
        expect(contacts.locator('legend')).to_have_text('Контакты')
        expect(messages.locator('legend')).to_have_text('Каналы для сообщений')
        for name in ('site_enabled','phone_required'):self.assertEqual(contacts.locator('[name="'+name+'"]').count(),1)
        for name in ('telegram_required','whatsapp_required','vk_required','email_required','message_match'):self.assertEqual(messages.locator('[name="'+name+'"]').count(),1)
        self.assertEqual(messages.locator('[name="site_enabled"],[name="phone_required"],[name="include_unrated"]').count(),0)
        messages.locator('[name="email_required"]').check();expect(p.locator('.lw-row')).to_have_count(4)
        messages.locator('[name="telegram_required"]').check();messages.locator('[name="message_match"]').select_option('all');expect(p.locator('.lw-row')).to_have_count(4)
        p.reload();expect(messages.locator('[name="message_match"]')).to_have_value('all')
        for width in (1440,390,320):
            p.set_viewport_size({'width':width,'height':1100})
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[]);self.assertEqual(self.external,[])

if __name__=='__main__':unittest.main()
