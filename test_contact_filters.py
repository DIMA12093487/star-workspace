"""Offline public-contact qualification contract; no production/network."""
import json, threading, unittest
import maps_reader as m
from test_maps_reader import row

class ContactFilters(unittest.TestCase):
 def settings(self,**kw):
  return dict(query='TESTONLY',city='Москва',limit=1,ranges_mode=True,until_target=True,finish_target=True,branches_enabled=False,reviews_enabled=False,rating_enabled=False,contact_filters_version=1,**kw)
 def run_rows(self,rows,sites=None,settings=None,event=None,emit=None):
  calls=[]
  def fetch(url):
   calls.append(url)
   if url.startswith('https://yandex.ru/'):return json.dumps(rows)
   value=(sites or {}).get(url,'<p>TESTONLY no contacts</p>')
   if isinstance(value,Exception):raise value
   return value
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings or self.settings(),emit or (lambda _:None),event or threading.Event())
  return out,calls
 def test_settings_defaults_and_validation(self):
  s=m.validate_settings(dict(query='TESTONLY',city='Москва'))
  self.assertEqual(s.get('contact_filters_version'),0)
  self.assertIs(s.get('vk_required'),False)
  self.assertEqual(s.get('message_match'),'any')
  for bad in ({'contact_filters_version':True},{'contact_filters_version':3},{'vk_required':1},{'message_match':'maybe'}):
   with self.assertRaises(ValueError):m.validate_settings(dict(query='TESTONLY',city='Москва')|bad)

 def test_refill_after_enrichment_failure_phone_and_any_messages(self):
  rows=[row(str(n),url='https://testonly.example/'+str(n))|{'fullAddress':'Москва, TESTONLY'} for n in (101,102,103)]
  sites={'https://testonly.example/101':'<p>TESTONLY phone only</p>','https://testonly.example/102':'<a href="https://t.me/testonlybusiness">TG</a>','https://testonly.example/103':'<a href="https://wa.me/79991234567">WA</a>'}
  out,calls=self.run_rows(rows,sites,self.settings(phone_required=True,whatsapp_required=True,telegram_required=True))
  self.assertEqual([r['key'] for r in out['results']],['org:102'])
  self.assertEqual(out['summary']['reason'],'limit_reached')
  self.assertEqual(calls.count('https://testonly.example/102'),1)
  self.assertNotIn('https://testonly.example/103',calls)
  self.assertEqual(out['summary']['rejection_counts'].get('message_required'),1)

class ContactPolicyCases(ContactFilters):
 def test_any_vs_all_and_phone_independent(self):
  rows=[row('101',urls=['https://t.me/testonlybusiness'])|{'phones':[]},row('102',urls=['https://wa.me/79991234567','https://t.me/testonlybusiness'])]
  out,_=self.run_rows(rows,settings=self.settings(telegram_required=True,whatsapp_required=True))
  self.assertEqual(out['results'][0]['key'],'org:101')
  for changes in ({'message_match':'all'},{'phone_required':True}):
   out,_=self.run_rows(rows,settings=self.settings(telegram_required=True,whatsapp_required=True,**changes))
   self.assertEqual(out['results'][0]['key'],'org:102')
 def test_vk_and_email_from_observed_contact_page(self):
  rows=[row(url='https://testonly.example/')]
  sites={'https://testonly.example/':'<a href="/contacts">Контакты</a>','https://testonly.example/contacts':'<a href="https://vk.ru/testonlybusiness">VK</a><a href="mailto:hello@testonly.example">Почта</a>'}
  out,calls=self.run_rows(rows,sites,self.settings(vk_required=True,email_required=True,message_match='all'))
  self.assertEqual(len(out['results']),1)
  self.assertEqual(out['results'][0]['emails'],['hello@testonly.example'])
  self.assertEqual(calls.count('https://testonly.example/contacts'),1)
 def test_website_absence_does_not_count_social_hosts_as_websites(self):
  for social in ('https://telegram.me/testonlybusiness','https://vk.ru/testonlybusiness','https://api.whatsapp.com/send?phone=79991234567'):
   with self.subTest(social=social):
    out,calls=self.run_rows([row(urls=[social]),row('102',url='https://testonly.example/')],settings=self.settings(site_enabled=True,site_mode='without'))
    self.assertEqual([r['key'] for r in out['results']],['org:101'])
    self.assertFalse(any('testonly.example' in u for u in calls))
 def test_invalid_or_generic_links_cannot_meet_required_channel(self):
  for field,links in (('telegram_required',['https://t.me/','https://t.me/share/url?url=https://example.com']),('whatsapp_required',['https://wa.me/','https://api.whatsapp.com/send','https://wa.me/notaphone']),('vk_required',['https://vk.com/','https://vk.com/share.php?url=https://example.com'])):
   with self.subTest(field=field):
    out,_=self.run_rows([row(urls=links)],settings=self.settings(**{field:True}))
    self.assertEqual(out['results'],[])
 def test_non_message_destinations_cannot_satisfy_channel_requirement(self):
  cases=[('telegram_required','https://t.me/+TESTONLYinvite123'),('telegram_required','https://t.me/joinchat/TESTONLYinvite123'),('whatsapp_required','https://whatsapp.com/channel/TESTONLYchannel123'),('whatsapp_required','https://whatsapp.com/chat/TESTONLYgroup123'),('vk_required','https://vk.com/wall-123_456'),('vk_required','https://vk.com/video-123_456')]
  for field,link in cases:
   with self.subTest(field=field,link=link):
    out,_=self.run_rows([row(urls=[link])],settings=self.settings(**{field:True}))
    self.assertEqual(out['results'],[],'invite/channel/post is not a direct message contact')
 def test_unavailable_site_cannot_supply_missing_channel(self):
  out,_=self.run_rows([row(url='https://testonly.example/')],{'https://testonly.example/':m.p.Unavailable('TESTONLY failure')},self.settings(telegram_required=True))
  self.assertEqual(out['results'],[])
 def test_cheap_rating_reject_never_fetches_site(self):
  s=self.settings(telegram_required=True);s.update(rating_enabled=True,rating_max=3)
  out,calls=self.run_rows([row(url='https://testonly.example/')],settings=s)
  self.assertEqual(out['results'],[])
  self.assertFalse(any('testonly.example' in u for u in calls))
 def test_legacy_modern_flags_stay_optional(self):
  s=self.settings(phone_required=True,telegram_required=True);s.pop('contact_filters_version')
  out,_=self.run_rows([row()|{'phones':[]}],settings=s)
  self.assertEqual(len(out['results']),1)
 def test_filtered_cancel_resume_and_binding(self):
  event=threading.Event()
  def emit(v):
   if len(v['results'])==1:event.set()
  s=self.settings(telegram_required=True);s['limit']=2
  out,_=self.run_rows([row(str(n),urls=['https://t.me/testonlybusiness']) for n in (101,102,103)],settings=s,event=event,emit=emit)
  self.assertEqual(out['status'],'cancelled')
  event.clear()
  reader=m.Reader(fetch=lambda u:self.fail('no repeated request'),sheets=lambda:set())
  resumed=reader.run(s,lambda _:None,event,resume=out['checkpoint'])
  self.assertEqual(len(resumed['results']),2)
  from search_checkpoint import validate_checkpoint
  for changed in ({'telegram_required':False},{'message_match':'all'},{'phone_required':True},{'site_mode':'without','site_enabled':True},{'contact_filters_version':0}):
   with self.subTest(changed=changed),self.assertRaises(ValueError):validate_checkpoint(out['checkpoint'],m.validate_settings(s|changed))
 def test_legacy_checkpoint_fingerprint_unchanged(self):
  from search_checkpoint import settings_fingerprint,_digest,OPTIONAL
  raw=dict(query='TESTONLY',city='Москва',ranges_mode=True,until_target=True)
  old={k:v for k,v in m.validate_settings(raw).items() if k not in OPTIONAL|{'contact_filters_version','vk_required','message_match','telegram_channel_required','vk_community_required','telegram_bot_required'}}
  self.assertEqual(settings_fingerprint(raw),_digest(old))
 def test_export_keeps_new_settings(self):
  import exports
  s=self.settings(vk_required=True,message_match='all')
  payload,_,_=exports.export_job(dict(id='a'*32,settings=s,results=[]),'json')
  saved=json.loads(payload)['settings']
  for key in ('contact_filters_version','vk_required','message_match'):self.assertEqual(saved.get(key),s[key])

 def test_invalid_site_link_and_hidden_markup_cannot_supply_channel(self):
  for html in ('<a href="https://t.me/share">Share</a>','<script>\'<a href="https://t.me/testonlybusiness">TG</a>\'</script><p>No contacts</p>','<!-- <a href="mailto:hello@testonly.example">Mail</a> --><p>No contacts</p>'):
   with self.subTest(html=html):
    out,_=self.run_rows([row(url='https://testonly.example/')],{'https://testonly.example/':html},self.settings(telegram_required=True,email_required=True))
    self.assertEqual(out['results'],[])
 def test_phone_from_site_is_qualified_and_no_channels_selected_is_unconstrained(self):
  out,_=self.run_rows([row(url='https://testonly.example/')|{'phones':[]}],{'https://testonly.example/':'<a href="tel:+79991234567">Phone</a>'},self.settings(phone_required=True))
  self.assertEqual(len(out['results']),1)
  self.assertEqual(out['results'][0]['telegram'],[]);self.assertEqual(out['results'][0]['whatsapp'],[])
 def test_pagination_refills_and_website_reject_is_cheap(self):
  calls=[]
  def fetch(url):
   calls.append(url)
   if '/search/' in url:return json.dumps([row('102',urls=['https://t.me/testonlybusiness'])] if '?page=2' in url else [row(url='https://testonly.example/')]) + ('' if '?page=2' in url else '<a href="?page=2">2</a>')
   self.fail('Website should have been cheaply rejected')
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(self.settings(site_enabled=True,site_mode='without',telegram_required=True),lambda _:None,threading.Event())
  self.assertEqual([r['key'] for r in out['results']],['org:102'])
  self.assertEqual(len(calls),2)

class ManagerPolicy(unittest.TestCase):
 def test_resume_preserves_explicit_policy_with_private_binding(self):
  import tempfile
  from pathlib import Path
  from unittest.mock import patch
  import server
  settings=ContactFilters().settings(phone_required=True,telegram_required=True,vk_required=True,message_match='any',site_enabled=True,site_mode='without')
  first=m.Reader(fetch=lambda u:json.dumps([row(urls=['https://t.me/testonlybusiness'])]),sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
  settings['limit']=2
  # Build a genuine cancellable checkpoint under the exact target settings.
  event=threading.Event()
  def emit(v):
   if v['results']:event.set()
  first=m.Reader(fetch=lambda u:json.dumps([row(urls=['https://t.me/testonlybusiness']),row('102',urls=['https://vk.com/testonlybusiness'])]),sheets=lambda:set()).run(settings,emit,event)
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
   store=server.Store(Path(tmp)); manager=server.Manager(store)
   job=store.create(dict(kind='maps',settings=settings))
   store.update(job['id'],first)
   try:
    with patch('server.threading.Thread') as worker:
     worker.return_value.is_alive.return_value=False
     resumed=manager.resume(job['id'])
    for k in ('phone_required','telegram_required','vk_required','message_match','site_enabled','site_mode','contact_filters_version'):self.assertEqual(resumed['settings'][k],settings[k],k)
    self.assertEqual(resumed['results'],first['results'])
    from search_checkpoint import validate_checkpoint
    validate_checkpoint(store.get_checkpoint(job['id']),resumed['settings'])
   finally:manager.close();store.close()

if __name__=='__main__':unittest.main()
