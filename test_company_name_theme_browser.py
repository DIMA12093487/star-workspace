"""Company name is a text action, not a filled button."""
import unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
class CompanyNameTheme(unittest.TestCase):
    def test_name_stays_transparent_in_all_interaction_states(self):
        css='\n'.join((ROOT/'web'/n).read_text(encoding='utf-8') for n in ('simple-parser.css','leads-workspace.css'))
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page()
                for provider in ('google','yandex','2gis'):
                    page.set_content(f'<style>{css}</style><body data-provider="{provider}"><div class="companies-panel"><table><tbody><tr><td><button type="button" class="company-name">TESTONLY company</button></td></tr></tbody></table></div></body>')
                    button=page.locator('.company-name')
                    for state in ('default','hover','focus'):
                        if state=='hover': button.hover()
                        if state=='focus': button.focus()
                        page.wait_for_timeout(300)
                        style=button.evaluate('e=>{let s=getComputedStyle(e);return [s.backgroundColor,s.backgroundImage,s.boxShadow]}')
                        self.assertEqual(style,['rgba(0, 0, 0, 0)','none','none'],(provider,state,style))
                    page.evaluate("window.clicked=false;document.querySelector('button').onclick=()=>window.clicked=true")
                    button.click()
                    self.assertTrue(page.evaluate('window.clicked'))
            finally: browser.close()
if __name__=='__main__': unittest.main()
