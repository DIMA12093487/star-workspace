"""TESTONLY new public settings survive JSON without expanding secret scope."""
import json,unittest
from exports import export_job

class UnifiedSettingsExport(unittest.TestCase):
 def test_new_contact_and_target_switches_survive_snapshot(self):
  settings={'query':'TESTONLY','city':'Москва','telegram_required':True,'whatsapp_required':False,'email_required':True,'until_target':True,'ranges_mode':True,'branches_max':None,'token':'TESTONLY-SECRET'}
  data,_,_=export_job({'id':'a'*32,'settings':settings,'results':[]},'json')
  saved=json.loads(data)['settings']
  self.assertEqual(saved,{k:v for k,v in settings.items() if k!='token'})
  self.assertNotIn('TESTONLY-SECRET',data.decode())

 def test_saved_statistics_survive_json_projection(self):
  progress={'stage':'finished','reviewed':12,'accepted':2,'elapsed_seconds':30.,'candidates_per_second':.4,'token':'TESTONLY-SECRET'}
  data,_,_=export_job({'id':'a'*32,'progress':progress,'results':[]},'json')
  self.assertEqual(json.loads(data)['progress'],{k:v for k,v in progress.items() if k!='token'})

if __name__=='__main__':unittest.main()
