"""Offline maps typed policy integration; injected fetch only."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

class MapsTypes(unittest.TestCase):
    def settings(self,**kw):
        return dict(query='TESTONLY',city='Москва',limit=1,ranges_mode=True,until_target=True,finish_target=True,branches_enabled=False,reviews_enabled=False,rating_enabled=False,contact_filters_version=2)|kw
    def run_case(self,links,settings=None,previews=None,rows=None):
        calls=[]
        def fetch(url):
            calls.append(url)
            if url.startswith('https://yandex.ru/'): return json.dumps(rows or [row(urls=links)])
            result=(previews or {}).get(url,'<p>unknown</p>')
            if isinstance(result,Exception): raise result
            return result
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings or self.settings(),lambda _:None,threading.Event())
        return out,calls
    def test_v2_settings_strict_and_numeric_personal(self):
        self.assertEqual(m.validate_settings(self.settings())['contact_filters_version'],2)
        for key in ('telegram_channel_required','vk_community_required'):
            for value in (1,None,'true'):
                with self.assertRaises(ValueError): m.validate_settings(self.settings(**{key:value}))
        out,calls=self.run_case(['https://vk.com/id123'],self.settings(vk_required=True))
        self.assertEqual(len(out['results']),1)
        self.assertEqual(out['results'][0]['social_contact_types'],{'https://vk.com/id123':'vk'})
        self.assertNotIn('https://vk.com/id123',calls)

    def test_preview_person_channel_bot_unknown_and_block_refill(self):
        personal='https://t.me/testperson'
        channel='https://t.me/testchannel'
        bot='https://t.me/testbot'
        previews={personal:'<a class="tgme_action_button_new">Send Message</a>',channel:'<div class="tgme_page_extra">12 subscribers</div><a class="tgme_action_button_new">View in Telegram</a>',bot:'<a class="tgme_action_button_new">Start Bot</a>'}
        for link,flag,accepted in [(personal,'telegram_required',True),(channel,'telegram_required',False),(channel,'telegram_channel_required',True),(bot,'telegram_required',False),('https://t.me/testunknown','telegram_required',False)]:
            out,calls=self.run_case([link],self.settings(**{flag:True}),previews)
            self.assertEqual(bool(out['results']),accepted,(link,out.get('error')))
            self.assertEqual(calls.count(link),1)
            if accepted: self.assertEqual(out['results'][0]['telegram'],[link])
        out,_=self.run_case([],self.settings(telegram_required=True),{channel:m.p.Blocked('blocked'),personal:previews[personal]},[row('101',urls=[channel]),row('102',urls=[personal])])
        self.assertEqual([x['key'] for x in out['results']],['org:102'])

    def test_post_and_vk_me_preserved_and_optional_preparation(self):
        post='https://t.me/testchannel/123'
        preview='<div class="tgme_page_extra">12 subscribers</div><a class="tgme_action_button_new">View in Telegram</a>'
        out,calls=self.run_case([post],self.settings(telegram_channel_required=True),{'https://t.me/testchannel':preview})
        self.assertEqual(len(out['results']),1)
        self.assertEqual(out['results'][0]['telegram'],[post])
        for link,field in [('https://vk.me/id123','vk'),('https://vk.me/club123','vk_community')]:
            out,_=self.run_case([link],self.settings(**{field+'_required':True}))
            self.assertEqual(len(out['results']),1)
            self.assertEqual(out['results'][0]['vk'],[link])
        out,calls=self.run_case(['https://t.me/testchannel'],previews={'https://t.me/testchannel':preview})
        self.assertEqual(out['results'][0]['social_contact_types']['https://t.me/testchannel'],'telegram_channel')
        self.assertEqual(calls.count('https://t.me/testchannel'),1)
    def test_v2_any_all_phone_and_legacy_new_flags_deny(self):
        links=['https://vk.com/id123','https://vk.com/club123']
        for mode in ('any','all'):
            out,_=self.run_case(links,self.settings(vk_required=True,vk_community_required=True,message_match=mode))
            self.assertEqual(len(out['results']),1)
        for version in (0,1):
            out,_=self.run_case(links,self.settings(contact_filters_version=version,vk_community_required=True))
            self.assertEqual(out['results'],[])

    def test_v2_nonmodern_filters_are_typed_too(self):
        out,_=self.run_case(['https://vk.com/id123'],self.settings(ranges_mode=False,until_target=False,finish_target=False,vk_required=True))
        self.assertEqual(len(out['results']),1)
        self.assertEqual(out['results'][0]['social_contact_types']['https://vk.com/id123'],'vk')

if __name__=='__main__': unittest.main()
