"""TESTONLY: account gate starts slightly after caller pacing clock."""
import unittest
import test_lead_registration as fixtures
class Pacing(unittest.TestCase):
    setUp=fixtures.EnrichmentTests.setUp
    tearDown=fixtures.EnrichmentTests.tearDown
    clock=fixtures.EnrichmentTests.clock
    wait=fixtures.EnrichmentTests.wait
    adapter=fixtures.EnrichmentTests.adapter
    run_enrich=fixtures.EnrichmentTests.run_enrich
    def test_caller_pacing_never_trips_its_own_service_rate_gate(self):
        original=self.store.registration.check; count=[0]
        def jittered(body,**kwargs):
            if count[0]==0:self.tick+=0.01
            count[0]+=1
            return original(body,**kwargs)
        self.store.registration.check=jittered
        rows=[{'key':'org:TESTONLY1','phones':['+12025550101']},{'key':'org:TESTONLY2','phones':['+12025550102']}]
        result=self.run_enrich(rows)
        self.assertEqual([r['registration_checks'][0]['status'] for r in result['results']],['confirmed','confirmed'])
        self.assertEqual(len(self.calls),2)
        self.assertGreaterEqual(self.calls[1][2]-self.calls[0][2],3)
if __name__=='__main__':unittest.main()
