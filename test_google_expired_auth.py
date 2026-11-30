"""TESTONLY revoked OAuth before request cannot poison export as uncertain create."""
import unittest
from unittest.mock import Mock,patch
from google.auth.exceptions import RefreshError
import google_export as g
class ExpiredAuth(unittest.TestCase):
 def test_refresh_rejected_is_definite_before_any_google_create(self):
  creds=Mock();creds.valid=False;creds.refresh.side_effect=RefreshError('invalid_grant: TESTONLY expired')
  with patch('google.oauth2.credentials.Credentials.from_authorized_user_file',return_value=creds),patch('urllib.request.urlopen') as request:
   with self.assertRaises(g.CreateRejected):g._google_request('POST','/v4/spreadsheets',{})
   request.assert_not_called()
if __name__=='__main__':unittest.main()
