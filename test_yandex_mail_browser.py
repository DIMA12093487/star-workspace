"""Yandex app-password UI: isolated requests, never real credentials."""
import unittest
from pathlib import Path
import newtest_account_unified_browser as fixture

ROOT = Path(__file__).resolve().parent

class YandexMailUI(unittest.TestCase):
    def setUp(self):
        fixture.STAGE = ROOT / '.staging/yandex-mail/web'
        fixture.UnifiedAccounts.setUp(self)
        self.accounts = [dict(id='one', phase='disconnected', manual_supported=True,
                              oauth_providers=[dict(id='yandex', name='Яндекс Почта', available=False)])]
    tearDown = fixture.UnifiedAccounts.tearDown
    open = fixture.UnifiedAccounts.open

    def test_yandex_direct_setup_uses_fixed_tls_servers_and_clears_secret(self):
        self.open('email')
        p = self.page
        p.locator('.aw-service-select').select_option('yandex')
        self.assertEqual(p.get_by_label('Пароль приложения', exact=True).count(), 1)
        self.assertEqual(p.get_by_label('Сервер IMAP').count(), 0)
        self.assertEqual(p.get_by_label('Сервер SMTP').count(), 0)
        self.assertEqual(self.posts, [])
        self.assertEqual(p.get_by_role('link', name='Создать пароль приложения в Яндекс ID').get_attribute('href'),
                         'https://id.yandex.ru/security/app-passwords')
        p.get_by_label('Почта', exact=True).fill('fixture@yandex.ru')
        p.get_by_label('Пароль приложения', exact=True).fill('TESTONLY')
        p.get_by_label('Запомнить подключение на этом компьютере').check()
        p.evaluate('window.oldPassword=document.querySelector("input[type=password]")')
        p.get_by_role('button', name='Подключить Яндекс Почту', exact=True).click()
        p.wait_for_timeout(100)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0][1], dict(method='manual', email='fixture@yandex.ru', password='TESTONLY',
                         remember=True, imap_host='imap.yandex.ru', imap_port=993,
                         smtp_host='smtp.yandex.ru', smtp_port=465))
        self.assertEqual(p.evaluate('oldPassword.value'), '')
        self.assertEqual(p.evaluate('localStorage.length'), 0)
        self.assertEqual(self.errors, [])

    def test_yandex_mobile_and_switching_forget_password(self):
        self.open('email')
        p = self.page
        p.locator('.aw-service-select').select_option('yandex')
        p.get_by_label('Пароль приложения', exact=True).fill('TESTONLY')
        p.evaluate('window.oldPassword=document.querySelector("input[type=password]")')
        p.get_by_role('button', name='Подключить вручную', exact=True).click()
        self.assertEqual(p.evaluate('oldPassword.value'), '')
        p.locator('.aw-service-select').select_option('yandex')
        self.assertEqual(p.get_by_label('Пароль приложения', exact=True).input_value(), '')
        for width in (390, 320):
            p.set_viewport_size(dict(width=width, height=900))
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
        p.get_by_label('Пароль приложения', exact=True).fill('TESTONLY')
        p.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
        self.assertEqual(p.get_by_label('Пароль приложения', exact=True).input_value(), '')
        self.assertEqual(self.posts, [])
        self.assertEqual(self.errors, [])

if __name__ == '__main__':
    unittest.main()
