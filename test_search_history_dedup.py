"""TESTONLY: production Manager wiring must dedupe unimported past job results."""
import json,threading,tempfile,unittest
from pathlib import Path
import server
import maps_reader as m
from test_maps_reader import row

class SearchHistoryDedup(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='parser-history-dedup-');self.addCleanup(self.tmp.cleanup)
  self.store=server.Store(Path(self.tmp.name));self.addCleanup(self.store.close)
 def seed(self,records,status='partial'):
  old=self.store.create({'kind':'maps','settings':{'query':'автосервис','city':'Москва'}})
  self.store.update(old['id'],{'status':status,'results':records})
  return old['id']
 def run_search(self,rows):
  job=self.store.create({'kind':'maps','settings':{'query':'автосервис','city':'Москва','limit':5}})
  manager=server.Manager(self.store);self.addCleanup(manager.close)
  reader=manager.reader_factory(self.store.path/'evidence'/job['id']);calls=[]
  def fetch(url):calls.append(url);return json.dumps(rows,ensure_ascii=False)
  reader.fetch=fetch;reader.sheets=lambda:set()
  result=reader.run(job['settings'],lambda changes:self.store.update(job['id'],changes),threading.Event())
  self.store.update(job['id'],result)
  return result,calls
 def test_saved_unimported_company_is_not_new_again(self):
  self.seed([{'key':'org:185911388127','name':'TESTONLY Ddcar Авто','maps_url':'https://yandex.ru/maps/org/testonly/185911388127/'}])
  self.assertEqual(self.store.leads(),[])
  result,calls=self.run_search([row('185911388127')|{'title':'TESTONLY Ddcar Авто'}])
  self.assertEqual(result['results'],[],'old search results must participate without an import')
  self.assertEqual(result['summary']['rejection_counts'],{'already_known':1})
  self.assertEqual(len(calls),1)

 def test_known_chain_cannot_return_as_new_branch_or_renamed_brand(self):
  self.seed([{'key':'org:101','name':'TESTONLY Old Brand','chain_id':'777'}])
  result,calls=self.run_search([row('102',chain={'id':'777'})|{'title':'TESTONLY New Label'}])
  self.assertEqual(result['results'],[],'same chain is still the same company despite a new branch/name')
  self.assertEqual(result['summary']['rejection_counts'],{'already_known':1})
  self.assertEqual(len(calls),1,'known chain must be rejected before enrichment')

 def test_site_identity_survives_changed_card_and_name(self):
  self.seed([{'key':'org:101','name':'TESTONLY Old','site':'https://www.testonly-example.ru/about'}])
  result,_=self.run_search([row('102',urls=['https://testonly-example.ru/'])|{'title':'TESTONLY Other'}])
  self.assertEqual(result['results'],[])
 def test_same_name_without_shared_company_identity_is_not_a_duplicate(self):
  self.seed([{'key':'org:101','name':'Пекарня','address':'Москва, Старая улица, 1'}])
  result,_=self.run_search([row('102')|{'title':'Пекарня','fullAddress':'Москва, Новая улица, 2'}])
  self.assertEqual([x['key'] for x in result['results']],['org:102'],
                   'a name alone must not blacklist another Maps card at a different address')
  self.assertEqual(result['summary']['rejection_counts'],{})

 def test_modern_contact_search_does_not_reject_unrelated_same_name(self):
  old=self.seed([{'key':'org:101','name':'TESTONLY Пекарня'}])
  self.store.import_leads({'job_id':old,'keys':['org:101']})
  self.store.update(old,{'results':[]})
  settings=dict(query='TESTONLY',city='Москва',limit=1,ranges_mode=True,
                until_target=True,finish_target=True,branches_enabled=False,
                reviews_enabled=False,rating_max=4,site_enabled=False,
                contact_filters_version=1,phone_required=True,
                telegram_required=True,whatsapp_required=True,vk_required=True,
                email_required=True,message_match='any')
  job=self.store.create({'kind':'maps','settings':settings})
  manager=server.Manager(self.store);self.addCleanup(manager.close)
  reader=manager.reader_factory(self.store.path/'evidence'/job['id'])
  candidate=row('102',urls=['https://t.me/testonlybusiness'])|{
      'title':'TESTONLY Пекарня','ratingData':{'ratingValue':3.5,'reviewCount':20},
      'fullAddress':'Москва, Новая улица, 2'}
  reader.fetch=lambda url:json.dumps([candidate],ensure_ascii=False)
  result=reader.run(job['settings'],lambda changes:self.store.update(job['id'],changes),threading.Event())
  self.assertEqual([x['key'] for x in result['results']],['org:102'])
  self.assertEqual(result['summary']['reason'],'limit_reached')
  self.assertEqual(result['summary']['rejection_counts'],{})

 def test_exact_card_is_still_known_after_rename(self):
  self.seed([{'key':'org:101','name':'TESTONLY Old name'}])
  result,_=self.run_search([row('101')|{'title':'TESTONLY Renamed'}])
  self.assertEqual(result['results'],[])
  self.assertEqual(result['summary']['rejection_counts'],{'already_known':1})

 def test_new_company_still_passes(self):
  self.seed([{'key':'org:101','name':'TESTONLY Old','chain_id':'777'}])
  result,_=self.run_search([row('102',chain={'id':'888'})|{'title':'TESTONLY New'}])
  self.assertEqual([x['key'] for x in result['results']],['org:102'])
 def test_cancelled_job_accepted_results_are_known_but_rejections_are_not(self):
  old=self.seed([{'key':'org:101','name':'TESTONLY Old'}],status='cancelled')
  self.store.update(old,{'summary':{'rejected_samples':[{'key':'org:102','name':'TESTONLY Rejected'}]}})
  result,_=self.run_search([row('101')|{'title':'TESTONLY Old'},row('102')|{'title':'TESTONLY Rejected'}])
  self.assertEqual([x['key'] for x in result['results']],['org:102'])
 def test_unreadable_history_fails_closed_before_fetch(self):
  old=self.seed([]);self.store.update(old,{'results':{'malformed':'TESTONLY'}})
  result,calls=self.run_search([row('102')])
  self.assertEqual(result['status'],'failed');self.assertEqual(calls,[])
 def test_current_job_is_not_its_own_history_and_read_has_no_writes(self):
  current=self.store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
  self.store.update(current['id'],{'results':[{'key':'org:101','name':'TESTONLY Current','chain_id':'777'}]})
  manager=server.Manager(self.store);self.addCleanup(manager.close)
  before=self.store.jobs()
  self.assertEqual(manager.search_known(current['id']),set())
  self.assertEqual(self.store.jobs(),before)

if __name__=='__main__':unittest.main()
