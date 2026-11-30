"""Offline conservative social identity contract."""
import unittest
import social_contact_types as s

class URLTypes(unittest.TestCase):
    def test_explicit_url_types_only(self):
        cases={'https://vk.com/id123':'vk','https://vk.ru/club12':'vk_community','https://vk.com/public12':'vk_community','https://vk.com/event12':'vk_community','https://vk.me/id123':'vk','https://vk.me/club12':'vk_community','https://t.me/s/example':'unknown','https://t.me/example/123':'unknown','https://t.me/example':'unknown','https://vk.com/example':'unknown','https://t.me/example_bot':'telegram_bot','https://vk.me/-123':'vk_community'}
        for url,kind in cases.items():
            with self.subTest(url=url): self.assertEqual(s.classify_url(url),kind)
        for url in ('https://t.me.evil.test/s/example','https://evil.test@t.me/s/example','https://t.me:444/s/example','https://t.me/share/url','https://vk.com/wall-12_34','https://t.me/s/share','https://t.me/iv/12','https://vk.com/id123?x=1','https://t.me\\@evil.test/s/example'):
            with self.subTest(url=url): self.assertEqual(s.classify_url(url),'unknown')

class MetadataTypes(unittest.TestCase):
    def test_affirmative_exact_published_metadata_and_conflicts(self):
        facts={'telegram':['https://t.me/person','https://t.me/channel','https://t.me/group','https://t.me/bot','https://t.me/unknown'], 'vk':['https://vk.com/id12','https://vk.com/club12','https://vk.com/vanity'], 'social_contact_types':{'https://t.me/person':'telegram','https://t.me/channel':'telegram_channel','https://t.me/group':'telegram_group','https://t.me/bot':'telegram_bot','https://t.me/unknown':'invalid','https://vk.com/id12':'vk_community','https://vk.com/vanity':'telegram','https://t.me/absent':'telegram'}}
        self.assertEqual(s.typed_contacts(facts),{'telegram':['https://t.me/person'],'telegram_channel':['https://t.me/channel'],'telegram_bot':[],'vk':[],'vk_community':['https://vk.com/club12']})
        self.assertEqual(s.typed_contacts({'vk':['https://vk.com/id12'],'social_contact_types':{'https://vk.com/id12':'unknown'}})['vk'],[])
        self.assertEqual(s.typed_contacts({'vk':['https://vk.com/id12']})['vk'],['https://vk.com/id12'])
        self.assertEqual(s.typed_contacts({'telegram':'https://t.me/person','social_contact_types':[]}),dict.fromkeys(s.KEYS,[]))

class PreviewTypes(unittest.TestCase):
    def test_telegram_preview_structural_proof(self):
        url='https://t.me/testonly'
        def page(extra,button): return '<div class="tgme_page"><div class="tgme_page_extra">'+extra+'</div><a class="tgme_action_button_new">'+button+'</a></div>'
        for extra,button,kind in [('123 subscribers','View in Telegram','telegram_channel'),('123 members','View in Telegram','telegram_group'),('@testonly','Send Message','telegram'),('@testonly','Start Bot','telegram_bot'),('123 subscribers','Send Message','unknown')]:
            with self.subTest(kind=kind): self.assertEqual(s.classify_page(url,page(extra,button)),kind)
        for html in ('<p>123 subscribers View in Telegram</p>','<script>'+page('123 subscribers','View in Telegram')+'</script>','<!-- '+page('123 subscribers','View in Telegram')+' -->','<title>Send Message</title>'):
            self.assertEqual(s.classify_page(url,html),'unknown')
        self.assertEqual(s.classify_page('https://t.me/testonly/123',page('123 members','View in Telegram')),'telegram_group')
        self.assertEqual(s.classify_page(url,page('123 monthly users','Launch')),'telegram_bot')
    def test_vk_structured_identity_not_titles_or_subscribers(self):
        url='https://vk.com/testonly'
        for typ,kind in [('Person','vk'),('User','vk'),('Group','vk_community'),('Organization','vk_community')]:
            html='<script type="application/ld+json">{"@type":"'+typ+'","url":"'+url+'"}</script>'
            self.assertEqual(s.classify_page(url,html),kind)
        self.assertEqual(s.classify_page(url,'<link rel="canonical" href="https://vk.com/id123">'),'unknown')
        self.assertEqual(s.classify_page(url,'<title>User Group</title><p>100 subscribers</p>'),'unknown')
        self.assertEqual(s.classify_page(url,'<script type="application/ld+json">{"@type":"Person","url":"https://vk.com/someoneelse"}</script>'),'unknown')
        self.assertEqual(s.classify_page(url,'<script type="application/ld+json">{"@type":"Person","url":"'+url+'"}</script><link rel="canonical" href="https://vk.com/club123">'),'unknown')

class SharedIntegration(unittest.TestCase):
    def test_account_normalization_cache_bound_and_cancellation(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return '<div class="tgme_page_extra">12 members</div><a class="tgme_action_button_new">View in Telegram</a>'
        facts={'telegram':['https://t.me/testonly','https://t.me/s/testonly/12','https://t.me/testonly/34']}
        original=list(facts['telegram'])
        s.enrich_social_contacts(facts,fetch,{})
        self.assertEqual(calls,['https://t.me/testonly'])
        self.assertEqual(facts['telegram'],original)
        self.assertEqual(set(facts['social_contact_types'].values()),{'telegram_group'})
        many={'telegram':['https://t.me/testonly'+str(i) for i in range(30)]}
        calls.clear(); s.enrich_social_contacts(many,fetch,{})
        self.assertEqual(len(calls),20)
        self.assertEqual(list(many['social_contact_types'].values()).count('unknown'),10)
        class Cancelled(Exception): pass
        def stop(): raise Cancelled()
        with self.assertRaises(Cancelled): s.enrich_social_contacts({'telegram':['https://t.me/testonly']},fetch,{},check=stop)
    def test_shared_message_failure_contract(self):
        row={'telegram':['https://t.me/testonly'],'vk':['https://vk.com/club123'],'phones':[],'emails':['a@example.test'],'social_contact_types':{'https://t.me/testonly':'telegram_channel'}}
        settings={'contact_filters_version':2,'telegram_required':True,'telegram_channel_required':True,'message_match':'any'}
        self.assertIsNone(s.message_contact_failure(row,settings))
        self.assertEqual(s.message_contact_failure(row,settings|{'message_match':'all'}),'message_required')
        self.assertEqual(s.message_contact_failure(row,settings|{'phone_required':True}),'phone_required')
        for version in (0,1): self.assertEqual(s.message_contact_failure(row,settings|{'contact_filters_version':version}),'message_required')

    def test_post_group_does_not_become_channel_and_raw_aliases(self):
        facts={'telegram_urls':['https://t.me/testgroup/12'],'telegram_url':'https://t.me/testperson','vk_urls':['https://vk.com/id123'],'social_contact_types':{'https://t.me/testgroup/12':'telegram_group','https://t.me/testperson':'telegram'}}
        self.assertEqual(s.canonical_url('https://telegram.me/s/TestGroup/12'),'https://t.me/testgroup')
        self.assertEqual(s.typed_contacts(facts)['telegram'],['https://t.me/testperson'])
        self.assertEqual(s.typed_contacts(facts)['vk'],['https://vk.com/id123'])
        calls=[]
        s.enrich_social_contacts(facts,lambda u:calls.append(u),cache={})
        self.assertEqual(calls,[])
        evil={'telegram':['https://t.me/testperson']}
        s.enrich_social_contacts(evil,lambda u:{'url':'https://evil.test/testperson','html':'<a class="tgme_action_button_new">Send Message</a>'})
        self.assertEqual(evil['social_contact_types']['https://t.me/testperson'],'unknown')

    def test_normalized_metadata_conflict_and_monthly_users_never_person(self):
        facts={'telegram':['https://t.me/testonly','https://t.me/testonly/12'],'social_contact_types':{'https://t.me/testonly':'telegram','https://t.me/testonly/12':'telegram_channel'}}
        self.assertEqual(s.typed_contacts(facts)['telegram'],[])
        self.assertEqual(s.typed_contacts(facts)['telegram_channel'],[])
        self.assertEqual(s.classify_page('https://t.me/testonly','<div class="tgme_page_extra">12 monthly users</div><a class="tgme_action_button_new">Send Message</a>'),'unknown')

if __name__=='__main__': unittest.main()
