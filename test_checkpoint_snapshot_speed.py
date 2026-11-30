"""Checkpoint CPU regression: JSON-only snapshot and one detached publication."""
import copy
import json
import threading
import unittest
from unittest.mock import patch
import maps_reader as m
from test_measured_speed import SETTINGS,seed

class CheckpointSnapshotSpeedTests(unittest.TestCase):
    def test_reader_never_recopies_already_detached_checkpoint_on_publish(self):
        original=copy.deepcopy
        redundant=[]
        def tracked(value,*a,**kw):
            if isinstance(value,dict) and 'checkpoint' in value:
                redundant.append(True)
            return original(value,*a,**kw)
        with patch.object(m.copy,'deepcopy',tracked):
            out=m.Reader(fetch=lambda _:json.dumps([seed('101')]),sheets=lambda:set()).run(SETTINGS,lambda _:None,threading.Event())
        self.assertEqual(out['status'],'completed')
        self.assertEqual(redundant,[], 'Sealed detached cache snapshot must not be deep-copied a second time')

    def test_sealing_uses_single_json_snapshot_without_python_graph_walk(self):
        from search_checkpoint import seal_checkpoint
        state={'phase':'collecting','sourcecache':{'url':{'rows':[{'id':'101','rating':3.5}]}}}
        with patch('search_checkpoint.copy.deepcopy',side_effect=AssertionError('redundant Python graph traversal')):
            sealed=seal_checkpoint(m.validate_settings(SETTINGS),state)
        state['sourcecache']['url']['rows'][0]['rating']=5
        self.assertEqual(sealed['sourcecache']['url']['rows'][0]['rating'],3.5)
        self.assertEqual(json.loads(json.dumps(sealed)),sealed)

if __name__=='__main__':unittest.main()
