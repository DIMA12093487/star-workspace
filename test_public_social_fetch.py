import unittest
from public_social_fetch import public_destination, scoped_public_html

class PublicFetchTests(unittest.TestCase):
    def test_only_original_public_social_identity(self):
        for url in ('http://127.0.0.1/', 'https://vk.com.evil.org/id1', 'https://vk.com/login', 'https://t.me/+invite', 'file:///etc/passwd','https://vk.com/id1?act=send','https://vk.com/id1#secret'):
            with self.subTest(url=url):
                with self.assertRaises(ValueError): public_destination(url)
        self.assertEqual(public_destination('https://vk.com/club123'),'https://vk.com/club123')

    def test_scoped_markup_is_not_feed_or_self_username(self):
        html='<html><head><title>Business</title></head><body><div data-testid="group-info-more-info">Ещё</div><main>POST @unrelated</main><div data-testid="community-info-modal"><div data-testid="community-info-screen-name">self</div><div data-testid="community-info-phone"><a href="tel:+79991112233">+79991112233</a></div><div data-testid="community-info-description">Запись</div></div><script>secret()</script></body></html>'
        s=scoped_public_html(html)
        self.assertIn('community-info-phone',s)
        self.assertNotIn('unrelated',s)
        self.assertNotIn('secret',s)
        self.assertNotIn('community-info-screen-name',s)
        self.assertIn('group-info-more-info',s)

    def test_contacts_modal_and_description_but_not_other_dialogs(self):
        html='<div role="dialog" data-testid="community-contacts-modal"><a href="/id123">Иван</a></div><div role="dialog" data-testid="login-modal">password</div><div class="tgme_page_description">По рекламе @manager</div>'
        s=scoped_public_html(html)
        self.assertIn('Иван',s); self.assertIn('По рекламе',s); self.assertNotIn('password',s)

if __name__=='__main__':unittest.main()
