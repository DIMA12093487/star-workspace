"""TESTONLY fully offline Reader contact-page fixtures; no real services."""
import json
import threading
import unittest
from unittest.mock import patch
import maps_reader as m

HOME = 'https://testonly.example/'
CONTACT = HOME + 'team/contact'


class ContactPageEmailTests(unittest.TestCase):
    def run_reader(self, homepage, contact='<p>TESTONLY email: office@testonly.example</p>', hook=None):
        calls = []
        event = threading.Event()
        clock = [0]
        row = dict(id='99101', title='TESTONLY Flowers', fullAddress='Россия, Москва, Тестовая, 1',
                   ratingData={'ratingValue': 4.0, 'reviewCount': 2}, status='open', categories=[],
                   phones=[{'number': '+7 999 123-45-67'}], url=HOME)
        def fetch(url):
            calls.append(url)
            if hook:
                hook(url, event, clock)
            if url.startswith('https://yandex.ru/maps/'):
                return json.dumps([row], ensure_ascii=False)
            value = homepage if url == HOME else contact
            if isinstance(value, Exception):
                raise value
            return value
        with patch.object(m.socket, 'getaddrinfo', side_effect=AssertionError('TESTONLY no DNS')), \
             patch.object(m.subprocess, 'run', side_effect=AssertionError('TESTONLY no subprocess/network')):
            result = m.Reader(fetch=fetch, sheets=lambda: set(), clock=lambda: clock[0]).run(
                {'query': 'цветы', 'city': 'Москва', 'limit': 1, 'budget_seconds': 10}, lambda _: None, event)
        return result, calls

    def test_home_relative_contact_email_and_separate_evidence(self):
        result, calls = self.run_reader('<p>TESTONLY home</p><a href="team/contact#email">Контакты</a>',
            '<p>TESTONLY email: office@testonly.example</p><a href="mailto:office@testonly.example">Email</a>'
            '<a href="tel:+79991234567">Phone</a><a href="tel:+79990000002">Phone</a>'
            '<a href="https://t.me/testonlycontacts">TG</a><a href="/more-contacts">Контакты</a>')
        self.assertEqual(calls[1:], [HOME, CONTACT])
        c = result['results'][0]
        self.assertEqual(c['emails'], ['office@testonly.example'])
        self.assertEqual(c['phones'], ['+79990000002', '+79991234567'])
        self.assertEqual(c['telegram'], ['https://t.me/testonlycontacts'])
        evidence = [e for e in c['evidence'] if e['kind'] == 'public_contacts']
        self.assertEqual([e['url'] for e in evidence], [HOME, CONTACT])
        self.assertTrue(all(e['checked_at'] for e in evidence))


    def test_unsafe_crossdomain_and_homepage_links_ignored(self):
        for href in ('https://other.testonly.example/contact', '//evil.example/contact',
                     'http://127.0.0.1/contact', 'https://user:pass@testonly.example/contact',
                     '#contacts', 'mailto:contact@testonly.example', 'tel:123',
                     'javascript:contact()', '/', HOME + '#contacts',
                     'https://testonly.example:444/contact', 'http://localhost/contact'):
            with self.subTest(href=href):
                result, calls = self.run_reader('<p>TESTONLY home</p><a href="' + href + '">Контакты</a>')
                self.assertEqual(calls[1:], [HOME])


    def test_unavailable_subpage_preserves_homepage_phones_and_success(self):
        result, calls = self.run_reader('<p>TESTONLY home</p><a href="tel:+79990000002">Phone</a>'
            '<a href="/team/contact">Contact us</a><a href="/contacts2">Contacts</a>',
            m.p.Unavailable('TESTONLY unavailable'))
        self.assertEqual(calls[1:], [HOME, CONTACT])
        c = result['results'][0]
        self.assertEqual(c['phones'], ['+79990000002', '+79991234567'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([e['url'] for e in c['evidence'] if e['kind'] == 'public_contacts'], [HOME])
        self.assertFalse(any(e['kind'] == 'public_contacts_unavailable' and e['url'] == HOME for e in c['evidence']))
        self.assertTrue(any('контакт' in n.casefold() and 'сохран' in n.casefold() for n in c['notes']))


    def test_existing_homepage_email_never_fetches_contact(self):
        result, calls = self.run_reader('<p>TESTONLY email: home@testonly.example</p>'
            '<a href="/team/contact">Контакты</a>')
        self.assertEqual(calls[1:], [HOME])
        self.assertEqual(result['results'][0]['emails'], ['home@testonly.example'])

    def test_no_observed_contact_link_means_no_guessed_fetch(self):
        result, calls = self.run_reader('<p>TESTONLY Контакты</p><a href="/products">Products</a>')
        self.assertEqual(calls[1:], [HOME])
        self.assertEqual(result['results'][0]['emails'], [])

    def test_cancel_and_deadline_at_contact_boundary_propagate(self):
        for mode in ('cancel', 'deadline', 'stopped', 'expired'):
            for boundary in (HOME, CONTACT):
                with self.subTest(mode=mode, boundary=boundary):
                    def hook(url, event, clock):
                        if url != boundary:
                            return
                        if mode == 'cancel': event.set()
                        elif mode == 'deadline': clock[0] = 10
                        elif mode == 'stopped': raise m.p.Stopped('TESTONLY stop')
                        else: raise m.p.BudgetExpired('TESTONLY deadline')
                    result, calls = self.run_reader('<p>TESTONLY home</p><a href="/team/contact">Contacts</a>', hook=hook)
                    self.assertEqual(result['summary']['reason'], 'cancelled' if mode in ('cancel', 'stopped') else 'deadline')
                    self.assertEqual(calls[1:], [HOME] if boundary == HOME else [HOME, CONTACT])
                    self.assertEqual(result['errors'], [])

    def test_captcha_and_blocked_never_try_alternative_pages(self):
        for homepage, contact in (
            ('<div class="smartcaptcha">TESTONLY</div><a href="/team/contact">Contacts</a>', ''),
            (m.p.Blocked('TESTONLY blocked'), ''),
            ('<p>TESTONLY home</p><a href="/team/contact">Contacts</a><a href="/other-contacts">Contacts</a>',
             '<div class="smartcaptcha">TESTONLY</div>'),
            ('<p>TESTONLY home</p><a href="/team/contact">Contacts</a><a href="/other-contacts">Contacts</a>',
             m.p.Blocked('TESTONLY blocked'))):
            with self.subTest(homepage=homepage, contact=contact):
                result, calls = self.run_reader(homepage, contact)
                self.assertEqual(calls[1:], [HOME, CONTACT] if isinstance(homepage, str) and homepage.startswith('<p>') else [HOME])
                self.assertEqual(result['results'][0]['emails'], [])

    def test_unquoted_observed_anchor_not_script_or_comment(self):
        result, calls = self.run_reader('<p>TESTONLY home</p>'
            '<!-- <a href="/fake-contact">Contacts</a> -->'
            '<script>let x = \'<a href="/script-contact">Contacts</a>\';</script>'
            '<a href=/team/contact><span>Связаться</span></a>')
        self.assertEqual(calls[1:], [HOME, CONTACT])
        self.assertEqual(result['results'][0]['emails'], ['office@testonly.example'])


    def test_first_safe_observed_match_only_and_normalized_host(self):
        result, calls = self.run_reader('<p>TESTONLY home</p>'
            '<a href="https://evil.example/contacts">Contacts</a>'
            '<a href="https://WWW.TESTONLY.EXAMPLE/team/contact#email">Реквизиты</a>'
            '<a href="/another-contact">Contacts</a>')
        self.assertEqual(calls[1:], [HOME, 'https://WWW.TESTONLY.EXAMPLE/team/contact'])
        self.assertEqual(result['results'][0]['emails'], ['office@testonly.example'])

    def test_href_keyword_alone_is_enough(self):
        result, calls = self.run_reader('<p>TESTONLY home</p><a href="/team/contact">Office</a>')
        self.assertEqual(calls[1:], [HOME, CONTACT])
        self.assertEqual(result['results'][0]['emails'], ['office@testonly.example'])


if __name__ == '__main__':
    unittest.main()
