"""Pinned public HTTP must not prefer an unreachable IPv6 over public IPv4."""
import subprocess,unittest
from unittest.mock import patch
import maps_reader as m
class PublicHTTPAddressTests(unittest.TestCase):
 def test_dual_stack_prefers_public_ipv4_without_disabling_ipv6(self):
  with patch.object(m,'resolve_public',return_value=['2001:4860:4860::8888','8.8.8.8']),patch.object(m.subprocess,'run') as run,patch.object(m.p,'assert_page'):
   def request(args,**kwargs):
    if 'example.com:443:8.8.8.8' in args:return subprocess.CompletedProcess(args,0,b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<html>TESTONLY</html>',b'')
    return subprocess.CompletedProcess(args,7,b'',b'TESTONLY IPv6 unavailable')
   run.side_effect=request
   self.assertEqual(m.SafeHTTP().get('https://example.com/'),'<html>TESTONLY</html>')
   args=run.call_args.args[0];self.assertIn('--resolve',args);self.assertIn('--noproxy',args);self.assertNotIn('-k',args)
 def test_ipv6_only_stays_pinned(self):
  with patch.object(m,'resolve_public',return_value=['2001:4860:4860::8888']),patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'HTTP/1.1 200 OK\r\n\r\n<html>TESTONLY</html>',b'')) as run,patch.object(m.p,'assert_page'):
   self.assertEqual(m.SafeHTTP().get('https://example.com/'),'<html>TESTONLY</html>')
   self.assertIn('example.com:443:[2001:4860:4860::8888]',run.call_args.args[0])
