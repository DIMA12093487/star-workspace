"""History-shaped mailing filters; isolated fixtures, no production writes."""
import unittest
from pathlib import Path
from playwright.sync_api import expect
import test_mailings_cleanup_browser as harness
harness.STAGE=harness.ROOT/'.staging/mailings-history-layout/web'

class HistoryLayout(unittest.TestCase):
    setUp=harness.MailingsCleanup.setUp
    stop_server=harness.MailingsCleanup.stop_server
    open=harness.MailingsCleanup.open
    def test_three_columns_and_bottom_toolbar(self):
        p=self.open()
        expect(p.locator('.mw-filter-heading')).to_have_count(1)
        expect(p.locator('.mw-filter-heading h2')).to_have_text('Фильтры')
        self.assertEqual(p.locator('.mw-filter-heading').get_by_role('button',name='Сбросить фильтры',exact=True).count(),1)
        for control in ('queries','city','status','priority','reply_state'):
            self.assertEqual(p.locator('.mw-filter-city [name="'+control+'"]').count(),1)
        self.assertEqual(p.locator('.mw-contact-column .mw-contact-filter').count(),1)
        self.assertEqual(p.locator('.mw-contact-column .lw-channel-filter').count(),1)
        self.assertEqual(p.locator('.mw-conditions-column [name="rating_enabled"]').count(),1)
        boxes=[p.locator(c).bounding_box() for c in ('.mw-filter-city','.mw-conditions-column','.mw-contact-column','.mw-filter-origin')]
        for before,after in zip(boxes,boxes[1:]):
            self.assertGreaterEqual(after['y'],before['y']+before['height'])
            self.assertAlmostEqual(before['x'],after['x'])
        for name in ('date_from','date_to','source'):
            self.assertEqual(p.locator('.mw-filter-origin [name="'+name+'"]').count(),1)
        for name in ('sort_by','sort_dir'):
            self.assertEqual(p.locator('.lw-list-panel .mw-list-sorting [name="'+name+'"]').count(),1)
            self.assertEqual(p.locator('.lw-filters [name="'+name+'"]').count(),0)
        names=p.locator('.lw-row .lw-company>strong')
        ascending=p.evaluate('(names)=>names.sort((a,b)=>a.localeCompare(b,"ru"))',names.all_text_contents())
        p.locator('[name=sort_by]').select_option('name');p.locator('[name=sort_dir]').select_option('asc')
        expect(names).to_have_text(ascending)
        p.reload(wait_until='networkidle');expect(p.locator('[name=sort_dir]')).to_have_value('asc');expect(names).to_have_text(ascending)
        p.locator('[name=sort_dir]').select_option('desc');expect(names).to_have_text(list(reversed(ascending)))
        p.get_by_role('button',name='Сбросить фильтры',exact=True).click()
        expect(p.locator('[name=sort_by]')).to_have_value('date');expect(p.locator('[name=sort_dir]')).to_have_value('desc')
        self.assertEqual(p.locator('.lw-row').count(),5)
        self.assertEqual(p.locator('.lw-list-panel').bounding_box()['width'],440)
        for width in (1440,1100,390,320):
            p.set_viewport_size({'width':width,'height':1100})
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
