"""Provider-published branch counts are not city-complete inventory claims."""
import os,subprocess,unittest
from pathlib import Path
from test_dgis_saved_website_refresh import DgisSavedWebsiteRefreshTests
from test_dgis_reader import synthetic_detail

ROOT=Path(__file__).resolve().parent
class BranchLabelTests(unittest.TestCase):
 def test_count_projection_keeps_manual_values(self):
  from selected_card_refresh import project
  for field in ('branches_total','exact_city_count','branches_min'):
   row=dict(branches_total=7,manual_fields=[field])
   project(row,dict(branches_total=25))
   self.assertEqual(row['branches_total'],7)

 def test_source_count_is_visible_without_becoming_an_exact_city_count(self):
  path=os.environ.get('REP_DGIS_BRANCH_JS',str(ROOT/'web/simple-parser.js'))
  script=r'''
const assert=require('node:assert/strict'),ui=require(process.argv[1]);
const row={source:'2gis',firm_id:'1',key:'2gis:1',name:'TESTONLY',address:'Москва',maps_url:'https://2gis.ru/moscow/firm/1'};
assert.equal(ui.branchCountLabel({...row,branches_total:13}),'Найдено 13');
assert.equal(ui.branchCountLabel({...row,branches_total:1}),'Найдено 1');
for(const value of [null,undefined,0,-1,1.5,'13',true,Infinity])assert.equal(ui.branchCountLabel({...row,branches_total:value}),'Найдено 1');
assert.equal(ui.branchCountLabel({...row,maps_url:'https://foreign.example/',branches_total:13}),'—');
'''
  out=subprocess.run(['node','-e',script,path],cwd=ROOT,capture_output=True,text=True,encoding='utf8')
  self.assertEqual(out.returncode,0,out.stdout+out.stderr)

class SavedCountTests(DgisSavedWebsiteRefreshTests):
 def test_refresh_projects_source_count_without_rewriting_original_or_city_count(self):
  self.manager.contact_refresh.fetch=lambda url:synthetic_detail(1).replace('</div></div>','</div><a href="/moscow/branches/99">25 филиалов</a></div>')
  selected=dict(self.row,key='2gis:1',firm_id='1',source='2gis',maps_url='https://2gis.ru/moscow/firm/1',branches_total=3)
  job=self.store.create(dict(kind='dgis',settings={'city':'Москва'}))
  self.store.update(job['id'],dict(status='completed',results=[selected]));original=self.store.get(job['id'])
  code,_=self.request('/api/contact-refresh',dict(kind='dgis',keys=['2gis:1']))
  self.assertEqual(code,202);self.manager.contact_refresh.join()
  row=next(j['results'][0] for j in self.request('/api/jobs')[1] if j['id']==job['id'])
  self.assertEqual(row['branches_total'],25)
  self.assertNotEqual(row.get('branches_exact'),True)
  self.assertIsNone(row.get('exact_city_count'))
  self.assertEqual(self.store.get(job['id']),original)
