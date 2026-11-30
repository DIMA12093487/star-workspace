"""Full account email stays visible; phone and credentials stay protected."""
import unittest
from pathlib import Path
import newtest_account_unified_browser as fixture

class AccountEmailVisible(unittest.TestCase):
    def setUp(self):
        fixture.STAGE = Path(__file__).resolve().parent / 'web'
        fixture.UnifiedAccounts.setUp(self)
        self.accounts = [dict(id='one', phase='connected', method='manual',
                              email='visible-account@yandex.ru', phone='+79991234567')]
    tearDown = fixture.UnifiedAccounts.tearDown
    open = fixture.UnifiedAccounts.open
    def test_full_email_but_phone_masked(self):
        self.open('email')
        p = self.page
        self.assertEqual(p.get_by_text('visible-account@yandex.ru', exact=True).count(), 1)
        self.assertNotIn('+79991234567', p.locator('.aw-details').inner_text())
        self.assertNotIn('v•••@yandex.ru', p.locator('.aw-details').inner_text())
        self.assertEqual(self.posts, [])
        self.assertEqual(self.errors, [])

if __name__ == '__main__':
    unittest.main()
