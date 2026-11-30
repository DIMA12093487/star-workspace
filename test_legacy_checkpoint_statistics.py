"""TESTONLY: replaying unaccepted legacy observations must not double rejections."""
import hashlib,json,tempfile,threading,unittest
from pathlib import Path
import maps_reader as m
from test_maps_reader import row
from search_checkpoint import bootstrap_reader_resume
class LegacyCounts(unittest.TestCase):
    def test_legacy_reaudit_counts_each_observed_id_once(self):
        settings={'query':'TESTONLY','city':'Москва','limit':3,'ranges_mode':True,'until_target':True,'rating_max':4.1,'branches_enabled':False}
        raw=[row(oid)|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':rating,'reviewCount':1}} for oid,rating in (('102',5),('103',5),('101',3.8))]
        html=json.dumps(raw)+'<a href="?page=2">2</a>';cancel=threading.Event()
        def emit(v):
            if len(v['results'])==1:cancel.set()
        first=m.Reader(fetch=lambda url:html,sheets=lambda:set()).run(settings,emit,cancel)
        self.assertEqual(first['progress']['rejected'],2)
        with tempfile.TemporaryDirectory() as tmp:
            url=first['summary']['discovery'][0]['url'];key=hashlib.sha256(url.encode()).hexdigest()[:20]
            Path(tmp,key+'.json').write_text(json.dumps({'url':url,'http_status':200,'curl_exit':0}),encoding='utf-8')
            Path(tmp,key+'.html').write_text(html,encoding='utf-8')
            settings['finish_target']=True
            job={'settings':settings,'results':first['results'],'progress':first['progress'],'summary':first['summary']}
            cp=bootstrap_reader_resume(job,tmp)
            def fetch(url):
                self.assertIn('?page=2',url)
                return json.dumps([row('104')|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':3.8,'reviewCount':1}},row('105')|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':3.8,'reviewCount':1}}])
            out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,threading.Event(),resume=cp)
        self.assertEqual(len(out['results']),3)
        self.assertEqual(out['progress']['rejected'],2)
        self.assertEqual(sum(out['summary']['rejection_counts'].values()),2)
        self.assertEqual(out['progress']['reviewed'],5)
if __name__=='__main__':unittest.main()
