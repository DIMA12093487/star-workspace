"""Metrics display must not inherit shortlist filters or depend on opening hours."""
import os,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
class MetricsDisplayTests(unittest.TestCase):
 def test_display_counts_and_unrated_points_are_independent_of_shortlist_filters(self):
  path=os.environ.get('REP_METRICS_JS',str(ROOT/'web/simple-parser.js'))
  script=r'''
const assert=require('node:assert/strict'),ui=require(process.argv[1]);
const d={source:'2gis',key:'2gis:1',firm_id:'1',name:'TESTONLY',address:'Москва',maps_url:'https://2gis.ru/moscow/firm/1'};
assert.equal(ui.branchCountLabel({...d,branches_total:13}),'Найдено 13');
assert.equal(ui.branchCountLabel(d),'Найдено 1');
const row={source:'yandex',key:'org:1',org_id:'1',name:'TESTONLY',city:'Москва',address:'Москва, Арбат, 1',maps_url:'https://yandex.ru/maps/org/1/',rating:null,reviews:29,status:'open',evidence:[{kind:'org_identity_from_ssr',url:'https://yandex.ru/maps/org/1/',checked_at:'2026-11-13T12:00:00Z'}]};
assert.equal(ui.branchCountLabel(row),'Найдено 1');
assert.equal(ui.branchCountLabel({...row,chain_id:'99',branch_scope:null}),'Найдено 1');
const branch={org_id:'2',chain_id:'99',maps_url:'https://yandex.ru/maps/org/2/',address:'Москва, Арбат, 2',status:'open',rating:4.8,reviews:10,source_url:'https://yandex.ru/maps/213/moscow/search/TESTONLY/',checked_at:'2026-11-13T12:00:00Z'};
const network={...row,chain_id:'99',branch_scope:'city',branch_evidence:[branch],currentWorkingStatus:{isOpenNow:false,text:'Закрыто до понедельника'}};
assert.equal(ui.problemPoints(network,{rating_max:4.3}).length,0); // Qualification unchanged.
const points=ui.problemPoints(network,{display_only:true,rating_enabled:true,rating_min:0,rating_max:5});
assert.equal(points.length,2);assert.equal(points.find(p=>String(p.org_id)==='2').rating,4.8);
assert.equal(ui.branchCountLabel(network),'Найдено 2');
assert.equal(ui.ratingLabel(null),'Нет рейтинга');assert.equal(ui.ratingLabel(0),'Нет рейтинга');
assert.equal(ui.ratingLabel(4.8),'4,8');
'''
  result=subprocess.run(['node','-e',script,path],cwd=ROOT,capture_output=True,text=True,encoding='utf8')
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
