"""Offline public contact fixtures; no network or private account access."""
import unittest
import importlib

class PublicContacts(unittest.TestCase):
    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('social_contact_enrichment'), 'public enrichment API must exist')
        return importlib.import_module('social_contact_enrichment')

    def test_telegram_description_only_with_published_label(self):
        api = self.api()
        url = 'https://t.me/shopnews'
        html = '''<div class="tgme_page_description">По вопросам рекламы: <a href="https://t.me/manager_one">Анна</a><br>Заказы: sales@example.org</div>
        <div class="tgme_widget_message">Автор @feed_author <a href="https://t.me/otherperson">Автор</a></div>'''
        details = api.extract_public_social_contacts(url, html)
        self.assertEqual(details, [
            dict(channel='telegram', url='https://t.me/manager_one', label='По вопросам рекламы: Анна', source_url=url),
            dict(channel='email', url='mailto:sales@example.org', label='Заказы', source_url=url)])

    def test_enrichment_fetches_known_community_and_classifies_discovered_person(self):
        api = self.api()
        self.assertTrue(hasattr(api, 'enrich_public_social_contacts'), 'bounded enrichment API missing')
        community = 'https://vk.com/club123'
        person = 'https://t.me/anna_manager'
        pages = {community: '<div class="group_contacts"><div class="group_contact"><a href="https://t.me/anna_manager">Анна</a> — Менеджер</div></div>', person: '<a class="tgme_action_button_new">Send Message</a>'}
        calls = []
        def fetch(url):
            calls.append(url)
            return pages[url]
        facts = dict(vk=[community], telegram=[], emails=[], phones=[])
        self.assertIs(api.enrich_public_social_contacts(facts, fetch), facts)
        self.assertEqual(calls, [community, person])
        self.assertEqual(facts['telegram'], [person])
        self.assertEqual(facts['social_contact_types'], {community:'vk_community', person:'telegram'})
        self.assertEqual(facts['public_contact_details'], [dict(channel='telegram',url=person,label='Анна — Менеджер',source_url=community)])

    def test_vk_scoped_modern_about_and_full_contact_dialog(self):
        api = self.api()
        url = 'https://vk.ru/shopnews'
        html = '''<button data-testid="group-info-more-info">Ещё</button>
        <div role="dialog" data-testid="community-info-modal" aria-label="Подробная информация">
          <div data-testid="community-info-description">Заказы @orders_manager</div>
          <div data-testid="community-info-phone"><a href="tel:+79991234567">+7 999 123-45-67</a></div>
          <div data-testid="community-info-screen-name">@shopnews</div>
        </div>
        <section aria-label="Контакты"><div class="people_row"><a href="/id123">Ирина</a> — Директор</div>
        <div class="people_row"><a href="/id123">Ирина</a> — Реклама</div></section>
        <div class="people_row"><a href="/id456">Случайный автор</a></div>'''
        details = api.extract_public_social_contacts(url, html)
        self.assertEqual([(d['channel'],d['url'],d['label']) for d in details], [
            ('telegram','https://t.me/orders_manager','Заказы'),
            ('phone','tel:+79991234567',''),
            ('vk','https://vk.com/id123','Ирина — Директор'),
            ('vk','https://vk.com/id123','Ирина — Реклама')])
        facts = {'vk':[url]}
        api.enrich_public_social_contacts(facts, lambda _: html, max_urls=1)
        self.assertEqual(facts['social_contact_types'][url], 'vk_community')

    def test_modern_full_contacts_modal_keeps_each_listitem_label(self):
        api = self.api()
        url = 'https://vk.com/bmwavtodom'
        # Same nested listitem/description/br shape as the cached public modal.
        html = '''<div role="dialog" aria-label="Контакты" data-testid="modalbox">
          <div><h4>Контакты</h4><button>Закрыть</button></div><div role="list">
          <div><div role="listitem"><div><span>\u00a0</span></div><div><span>АВТОДОМ на МКАД<br><a href="tel:74955005000">+7 (495) 500-50-00</a></span></div></div></div>
          <div><div role="listitem"><div><a href="/id123">Ирина</a></div><div>Реклама<br><a href="mailto:press@example.org">press@example.org</a></div></div></div>
          <div><div role="listitem"><div><a href="/id123">Ирина</a></div><div>Директор</div></div></div>
          </div></div><div role="listitem"><a href="/id456">Автор ленты</a></div>'''
        details = api.extract_public_social_contacts(url, html)
        self.assertEqual([(d['channel'], d['url'], d['label']) for d in details], [
            ('phone', 'tel:74955005000', 'АВТОДОМ на МКАД'),
            ('vk', 'https://vk.com/id123', 'Ирина · Реклама'),
            ('email', 'mailto:press@example.org', 'Ирина · Реклама'),
            ('vk', 'https://vk.com/id123', 'Ирина · Директор')])

    def test_modern_contact_row_break_preserves_name_and_description(self):
        api = self.api()
        html = '''<div role="dialog" aria-label="Контакты"><div role="listitem">
          <a href="/id123">Ирина</a><br>По вопросам рекламы<br>
          <a href="mailto:press@example.org">press@example.org</a>
        </div></div>'''
        details = api.extract_public_social_contacts('https://vk.com/shopnews', html)
        self.assertEqual([d['label'] for d in details], [
            'Ирина · По вопросам рекламы',
            'Ирина · По вопросам рекламы'])

    def test_modern_about_scopes_survive_exact_public_html_wrapper(self):
        api = self.api()
        url = 'https://vk.com/shopnews'
        scopes = '''<div data-testid="community-info-description">Заказы @orders_manager</div>
          <div data-testid="community-info-phone"><a href="tel:+79991234567">+7 999 123-45-67</a></div>
          <div data-testid="community-info-email"><a href="mailto:sales@example.org">sales@example.org</a></div>'''
        wrapper = '<html><head><meta charset="utf-8"></head><body><title>Магазин</title><button data-testid="group-info-more-info">Ещё</button>{}</body></html>'
        expected = [
            ('telegram', 'https://t.me/orders_manager', 'Заказы'),
            ('phone', 'tel:+79991234567', ''),
            ('email', 'mailto:sales@example.org', '')]
        for html in (wrapper.format(scopes), '<div role="dialog" data-testid="community-info-modal">' + scopes + '</div>'):
            with self.subTest(html=html[:100]):
                self.assertEqual([(d['channel'], d['url'], d['label']) for d in api.extract_public_social_contacts(url, html)], expected)
        for html in (scopes, wrapper.format('<article>' + scopes + '</article>'),
                     wrapper.format(scopes + '<article>Лента @feed_author</article>'),
                     wrapper.format(scopes).replace('group-info-more-info', 'unrelated-button')):
            with self.subTest(unsafe_html=html[:100]):
                self.assertEqual(api.extract_public_social_contacts(url, html), [])

    def test_no_script_template_feed_or_unsafe_endpoint(self):
        api = self.api()
        html = '''<template><div class="group_contact"><a href="https://vk.com/id123">Fake</a></div></template>
        <div class="group_contacts"><div class="group_contact">Контакты
        <a href="javascript:alert(1)">Bad</a><a href="https://127.0.0.1/x">Local</a>
        <a href="https://vk.com/away.php?to=https://t.me/eviluser">Redirect</a>
        <a href="https://t.me/share">Share</a><a href="https://t.me/shopnews">Self</a>
        <a href="https://wa.me/79991234567">WhatsApp</a></div></div>'''
        details = api.extract_public_social_contacts('https://t.me/shopnews', html)
        self.assertEqual(details, [])
        details = api.extract_public_social_contacts('https://vk.com/club123', html)
        self.assertFalse(any(d['url']=='https://vk.com/id123' for d in details))
        self.assertTrue(any(d['channel']=='whatsapp' for d in details))

    def test_maps_reader_v2_public_enrichment_and_legacy_unchanged(self):
        from test_maps_social_types import MapsTypes
        harness = MapsTypes()
        url = 'https://t.me/shopnews'
        preview = '<div class="tgme_page_extra">10 subscribers</div><a class="tgme_action_button_new">View in Telegram</a><div class="tgme_page_description">Обратная связь @ACFeedback_bot</div>'
        for version in (0,1,2):
            out, calls = harness.run_case([url], harness.settings(contact_filters_version=version), {url:preview, 'https://t.me/acfeedback_bot':'<a class="tgme_action_button_new">Start Bot</a>'})
            self.assertEqual(len(out['results']),1)
            facts = out['results'][0]
            self.assertIn(url,calls)
            self.assertIn('https://t.me/acfeedback_bot', facts['telegram'])
            self.assertEqual(facts['social_contact_types']['https://t.me/acfeedback_bot'],'telegram_bot')
            self.assertEqual(facts['public_contact_details'][0]['label'],'Обратная связь')

    def test_cache_shares_bodies_and_refetches_classification_only_cache(self):
        api = self.api()
        url = 'https://t.me/shopnews'
        html = '<div class="tgme_page_description">Заказы: sales@example.org</div>'
        calls = []
        cache = {url:'unknown'}
        def fetch(target):
            calls.append(target)
            return html
        a = {'telegram':[url, 'https://telegram.me/ShopNews/123']}
        b = {'telegram':['https://t.me/s/ShopNews']}
        api.enrich_public_social_contacts(a, fetch, cache)
        api.enrich_public_social_contacts(b, fetch, cache)
        self.assertEqual(calls,[url])
        self.assertEqual(a['emails'],b['emails'])
        self.assertEqual(b['public_contact_details'][0]['source_url'],'https://t.me/s/ShopNews')
        self.assertEqual(len(a['public_contact_details']),2)

    def test_bound_safe_fetch_destination_and_no_recursive_contact_expansion(self):
        api = self.api()
        url = 'https://t.me/shopnews'
        calls = []
        def fetch(target):
            calls.append(target)
            if target == url:
                return '<div class="tgme_page_description">Контакты @manager_one @manager_two</div>'
            return '<a class="tgme_action_button_new">Send Message</a><div class="tgme_page_description">@never_fetch</div>'
        facts = {'telegram':[url,'https://127.0.0.1/x','http://localhost/admin','https://t.me@127.0.0.1/fake']}
        api.enrich_public_social_contacts(facts,fetch,max_urls=2)
        self.assertEqual(calls,[url,'https://t.me/manager_one'])
        self.assertNotIn('https://t.me/never_fetch',facts['telegram'])
        self.assertEqual(facts['social_contact_types']['https://t.me/manager_two'],'unknown')
        for destination in ('http://127.0.0.1/a','https://t.me/otherperson'):
            row = {'telegram':[url]}
            api.enrich_public_social_contacts(row,lambda _:dict(url=destination,html='<div class="tgme_page_description">@unsafe_person</div>'))
            self.assertEqual(row['public_contact_details'],[])
        row = {'vk':['https://vk.ru/shopnews']}
        api.enrich_public_social_contacts(row,lambda _:dict(url='https://vk.com/shopnews',html='<div class="group_contacts">Почта: sales@example.org</div>'))
        self.assertEqual(row['emails'],['sales@example.org'])

    def test_cancellation_unavailable_unknown_and_raw_phone_shapes(self):
        api = self.api()
        def forbidden(_): self.fail('fetch must not run')
        api.enrich_public_social_contacts({'telegram':['https://t.me/shopnews']},forbidden,cancelled=lambda:True)
        class Budget(Exception): pass
        def check(): raise Budget()
        with self.assertRaises(Budget): api.enrich_public_social_contacts({'telegram':['https://t.me/shopnews']},forbidden,check=check)
        def unavailable(_): raise OSError('blocked')
        row = {'telegram':['https://t.me/shopnews']}
        api.enrich_public_social_contacts(row, unavailable)
        self.assertEqual(row['social_contact_types'],{'https://t.me/shopnews':'unknown'})
        self.assertEqual(row['public_contact_details'],[])
        row = {'vk':['https://vk.com/club123'],'phones':['+78005553535']}
        api.enrich_public_social_contacts(row,lambda _: '<div class="group_contact">Телефон: <a href="tel:+79991234567">+7 999 123-45-67</a></div>')
        self.assertEqual(row['phones'],['+78005553535','+79991234567'])
        self.assertTrue(all(isinstance(p,str) for p in row['phones']))

    def test_hidden_contacts_labels_and_generic_services(self):
        api = self.api()
        html = '<div class="group_contacts" hidden><div class="people_row"><a href="https://vk.com/id123">Анна</a><div>Директор</div></div><div class="people_row"><a href="https://vk.com/id123">Анна</a><div>Реклама</div></div></div>'
        details = api.extract_public_social_contacts('https://vk.com/club123',html)
        self.assertEqual([d['label'] for d in details],['Анна · Директор','Анна · Реклама'])
        self.assertEqual(api.extract_public_social_contacts('https://vk.com/club123','<p>Автор @feed_author sales@example.org</p>'),[])

    def test_business_whatsapp_links_long_labels_and_unknown_not_personal(self):
        api = self.api()
        source = 'https://t.me/shopnews'
        html = '<div class="tgme_page_description">' + 'Заказы ' * 70 + '<a href="https://api.whatsapp.com/send?phone=79991234567">WhatsApp</a><br><a href="https://wa.me/message/ABCDEF12">Бизнес</a><br><a href="https://api.whatsapp.com/send">Generic</a></div>'
        details = api.extract_public_social_contacts(source,html)
        self.assertEqual([d['url'] for d in details],['https://api.whatsapp.com/send?phone=79991234567','https://wa.me/message/ABCDEF12'])
        self.assertTrue(all(set(d)=={'channel','url','label','source_url'} and len(d['label'])<=300 for d in details))
        row = {'telegram':[source]}
        api.enrich_public_social_contacts(row,lambda _: '<div class="tgme_page_extra">10 members</div><a class="tgme_action_button_new">View in Telegram</a>')
        self.assertEqual(row['social_contact_types'][source],'telegram_group')
        self.assertEqual(row['telegram'],[source])

if __name__ == '__main__': unittest.main()
