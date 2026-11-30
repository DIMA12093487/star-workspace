"""TESTONLY benchmark accounting; synthetic rows, no live calls."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import benchmark_candidate_acquisition as b

class BenchmarkTests(unittest.TestCase):
    def test_workload_is_exact_observed_three_urls_and_rejects_other_hosts(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'source.json'
            urls=['https://yandex.ru/maps/213/moscow/search/test/'+x for x in ('','?page=2','?page=3')]
            path.write_text(json.dumps({'requests':[{'url':u} for u in urls]}),encoding='utf-8')
            self.assertEqual(b.workload(path),urls)
            path.write_text(json.dumps({'requests':[{'url':'http://127.0.0.1/'}]*3}),encoding='utf-8')
            with self.assertRaises(ValueError): b.workload(path)

    def test_union_excludes_overlap_and_uses_single_http_including_failures(self):
        for fail in (False,True):
            instances=[]; called=[]
            class HTTP:
                last_http_status=200
                def __init__(self,**kw): instances.append(self)
                def get(self,url):
                    called.append(url)
                    if fail and url=='2': raise RuntimeError('TESTONLY source failure')
                    return url
            module=SimpleNamespace(SafeHTTP=HTTP,parse_businesses=lambda text,**kw:[{'id':x} for x in {'1':['10','20'],'2':['20','30'],'3':['30','40']}[text]])
            with tempfile.TemporaryDirectory() as temp:
                result=b.measure(module,['1','2','3'],Path(temp))
            self.assertEqual(len(instances),1)
            self.assertEqual(result['fresh_unique'],2 if fail else 4)
            self.assertEqual(result['completed'],not fail)
            self.assertEqual(len(result['errors']),int(fail))
            self.assertEqual(called,['1','2'] if fail else ['1','2','3'])
            self.assertIsNone(result['reviewed_per_second'])

if __name__=='__main__': unittest.main()
