import json, threading, unittest
import maps_reader as m
from test_maps_reader import row

class FinishCheckpoint(unittest.TestCase):
 def settings(self, **kw):
  return dict(query='TESTONLY',city='Москва',limit=2,ranges_mode=True,until_target=True,finish_target=True,budget_seconds=10,branches_enabled=False,**kw)
 def test_collection_outlives_budget_and_preparation_has_own_clock(self):
  clock=[0]; calls=[]
  def fetch(url):
   calls.append(url); clock[0]+=601
   rows=[row(str(100+len(calls)))|{'fullAddress':'Москва, TESTONLY'}]
   return json.dumps(rows)+ ('<a href="?page=2">2</a>' if len(calls)==1 else '')
  out=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:clock[0]).run(self.settings(),lambda _:None,threading.Event())
  self.assertEqual(len(out['results']),2)
  self.assertEqual(out['status'],'completed')
  self.assertGreater(out['progress']['collection_elapsed_seconds'],600)
  self.assertEqual(out['progress']['preparation_elapsed_seconds'],0)
 def test_finish_requires_modern_contract(self):
  with self.assertRaises(ValueError):m.validate_settings(dict(query='x',city='Москва',finish_target=True))

class ResumeTests(FinishCheckpoint):
 def test_partial_batch_roundtrip_does_not_refetch_or_lose_rows(self):
  event=threading.Event(); calls=[]; snapshots=[]
  def fetch(url):
   calls.append(url)
   return json.dumps([row(str(n))|{'fullAddress':'Москва, TESTONLY'} for n in range(101,111)])
  def emit(value):
   snapshots.append(value)
   if len(value['results'])==6:event.set()
  settings=self.settings(); settings['limit']=10
  first=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,emit,event)
  self.assertEqual(len(first['results']),6)
  checkpoint=json.loads(json.dumps(first['checkpoint']))
  event.clear()
  out=m.Reader(fetch=lambda u:self.fail('repeated root '+u),sheets=lambda:set()).run(settings,lambda _:None,event,resume=checkpoint)
  self.assertEqual(len(out['results']),10)
  self.assertEqual(len({r['key'] for r in out['results']}),10)
  self.assertEqual([{k:v for k,v in r.items() if k not in ('preparation_status','preparation_outcome','contact_preparation')} for r in out['results'][:6]],[{k:v for k,v in r.items() if k not in ('preparation_status','preparation_outcome','contact_preparation')} for r in first['results']])
  self.assertEqual(out['status'],'completed')
 def test_corrupt_and_settings_mismatch_fail_closed(self):
  settings=self.settings()
  first=m.Reader(fetch=lambda u:json.dumps([row()|{'fullAddress':'Москва, TESTONLY'}]),sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
  cp=first['checkpoint']
  with self.assertRaises(ValueError):m.Reader().run(settings|{'rating_max':3},lambda _:None,threading.Event(),resume=cp)
  cp['acceptedresults']=[]
  with self.assertRaises(ValueError):m.Reader().run(settings,lambda _:None,threading.Event(),resume=cp)

 def test_cancel_after_successful_fetch_preserves_unprocessed_page(self):
  event=threading.Event()
  def fetch(url):
   event.set();return json.dumps([row(str(n))|{'fullAddress':'Москва, TESTONLY'} for n in (101,102)])
  first=m.Reader(fetch=fetch,sheets=lambda:set()).run(self.settings(),lambda _:None,event)
  self.assertEqual(first['status'],'cancelled')
  event.clear()
  out=m.Reader(fetch=lambda u:self.fail('repeated fetched page'),sheets=lambda:set()).run(self.settings(),lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
  self.assertEqual(len(out['results']),2)
 def test_true_block_retains_pending_and_source_exhaustion_is_partial(self):
  event=threading.Event()
  out=m.Reader(fetch=lambda u:'<div class="smartcaptcha">blocked</div>',sheets=lambda:set()).run(self.settings(),lambda _:None,event)
  self.assertEqual(out['summary']['reason'],'source_unavailable')
  self.assertTrue(out['checkpoint']['frontier'])
  self.assertEqual(out['status'],'failed')
  out=m.Reader(fetch=lambda u:json.dumps([row()|{'fullAddress':'Москва, TESTONLY'}]),sheets=lambda:set()).run(self.settings(),lambda _:None,event)
  self.assertEqual(out['status'],'partial')
  self.assertEqual(out['summary']['reason'],'source_exhausted')
 def test_bootstrap_legacy_actual_anchors_and_original_six(self):
  import tempfile, pathlib, hashlib
  from search_checkpoint import bootstrap_reader_resume
  settings=self.settings();settings['limit']=10
  event=threading.Event()
  def emit(v):
   if len(v['results'])==6:event.set()
  # A retained oversized legacy batch keeps the producer backpressured while
  # the six historical accepts are captured; pagination remains unconsumed.
  text=json.dumps([row(str(n))|{'fullAddress':'Москва, TESTONLY'} for n in range(101,301)])+'<a href="?page=2">2</a>'
  first=m.Reader(fetch=lambda u:text,sheets=lambda:set()).run(settings,emit,event)
  job=dict(settings=settings,results=first['results'],progress=first['progress'],summary=first['summary'])
  with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as temp:
   url=first['summary']['discovery'][0]['url'];key=hashlib.sha256(url.encode()).hexdigest()[:20]
   pathlib.Path(temp,key+'.json').write_text(json.dumps(dict(url=url,http_status=200,curl_exit=0)),encoding='utf-8')
   pathlib.Path(temp,key+'.html').write_text(text,encoding='utf-8')
   cp=bootstrap_reader_resume(job,temp)
   self.assertEqual(cp['acceptedresults'],first['results'])
   self.assertTrue(any(x[0].endswith('?page=2') for x in cp['frontier']))
   event.clear()
   out=m.Reader(fetch=lambda u:self.fail('no repeated root'),sheets=lambda:set()).run(settings,lambda _:None,event,resume=cp)
   self.assertEqual(len(out['results']),10)
   self.assertEqual(out['status'],'completed')

 def test_progress_only_emissions_omit_large_checkpoint(self):
  values=[]
  rows=[row(str(n))|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':4.9,'reviewCount':10}} for n in range(100,150)]
  settings=self.settings(rating_max=4.1)
  out=m.Reader(fetch=lambda u:json.dumps(rows),sheets=lambda:set()).run(settings,values.append,threading.Event())
  self.assertEqual(out['status'],'partial')
  self.assertGreater(len(values),50)
  self.assertLess(sum('checkpoint' in v for v in values),10)
 def test_bootstrap_keeps_newer_registration_snapshots(self):
  from search_checkpoint import bootstrap_reader_resume
  settings=self.settings()
  first=m.Reader(fetch=lambda u:json.dumps([row()|{'fullAddress':'Москва, TESTONLY'}]),sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
  first['results'][0]['registration_checks']={'telegram':{'status':'verified'}}
  job=dict(settings=settings,results=first['results'],checkpoint=first['checkpoint'])
  cp=bootstrap_reader_resume(job,'C:/not-used')
  self.assertEqual(cp['acceptedresults'][0]['registration_checks'],first['results'][0]['registration_checks'])

if __name__=='__main__': unittest.main()
