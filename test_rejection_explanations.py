"""TESTONLY: rejected observations are explained, never turned into leads."""
import json, threading, unittest
import maps_reader as m
from test_maps_reader import row

class RejectionExplanationTests(unittest.TestCase):
    def test_rating_and_unproven_network_explain_empty_result_without_relaxing_filters(self):
        rows=[row('9101')|{'title':'TESTONLY high','ratingData':{'ratingValue':5,'reviewCount':20}},row('9102')|{'title':'TESTONLY unknown chain','ratingData':{'ratingValue':4.1,'reviewCount':20}}]
        result=m.Reader(fetch=lambda u:json.dumps(rows),sheets=lambda:set()).run({'query':'стоматологии','city':'Москва','rating_max':4.2,'branches_min':4},lambda x:None,threading.Event())
        self.assertEqual(result['results'],[])
        self.assertEqual(result['summary'].get('rejection_counts'),{'rating_above_max':1,'chain_unproven':1})
        samples=result['summary']['rejected_samples']
        self.assertEqual(len(samples),2)
        self.assertEqual(samples[0]['name'],'TESTONLY high')
        self.assertEqual(samples[0]['rating'],5)
        self.assertEqual(samples[0]['reason'],'rating_above_max')
        self.assertTrue(samples[0]['source_url'].startswith('https://yandex.ru/maps/'))
        self.assertEqual(sum(result['summary']['rejection_counts'].values()),result['progress']['rejected'])

if __name__=='__main__':unittest.main()
