"""Offline native login contract. No installed browser is launched here."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class NativeFlowTests(unittest.TestCase):
    def test_saved_session_restore_closes_verifier_without_opening_native(self):
        import google_maps_auth as auth
        from unittest.mock import MagicMock
        verifier=MagicMock();verifier.signed_in.return_value=True
        with patch.object(auth,'LoginBrowser',return_value=verifier),patch.object(auth,'NativeChrome') as native:
            browser=auth.ManualLoginBrowser('offline-profile')
            self.assertTrue(browser.signed_in())
            verifier.close.assert_called_once()
            native.assert_not_called()
            browser.close()

    def test_unverified_saved_session_closes_before_normal_chrome(self):
        import google_maps_auth as auth
        events=[]
        class Verifier:
            def __init__(self,p):events.append('verify')
            def signed_in(self):return False
            def close(self):events.append('verify-close')
        class Native:
            def __init__(self,p):events.append('native-open')
            def close(self):events.append('native-close')
        with patch.object(auth,'LoginBrowser',Verifier),patch.object(auth,'NativeChrome',Native):
            browser=auth.ManualLoginBrowser('offline-profile')
            self.assertEqual(events,['verify','verify-close','native-open'])
            browser.close()

    def test_cancel_normal_login_closes_without_verifying_or_logout(self):
        import google_maps_auth as auth
        import threading
        observed=threading.Event();events=[]
        class Native:
            def __init__(self,p):pass
            def signed_in(self):observed.set();return False
            def is_closed(self):return False
            def close(self):events.append('graceful-close')
        with tempfile.TemporaryDirectory() as folder,patch.object(auth,'NativeChrome',Native),patch.object(auth,'LoginBrowser') as verifier:
            service=auth.GoogleMapsAuthService(folder,browser_factory=lambda p:auth.ManualLoginBrowser(p,verify_saved_first=False),poll_seconds=.005)
            service.start();self.assertTrue(observed.wait(2));service.cancel();service._thread.join(2)
            self.assertEqual(events,['graceful-close']);verifier.assert_not_called()
            self.assertEqual(service.status()['phase'],'disconnected')
            service.close()

    def test_close_failure_cannot_connect_or_start_verification(self):
        import google_maps_auth as auth
        class Native:
            def __init__(self,p):pass
            def signed_in(self):return True
            def close(self):raise RuntimeError('profile retained')
        with tempfile.TemporaryDirectory() as folder,patch.object(auth,'NativeChrome',Native),patch.object(auth,'LoginBrowser') as verifier:
            service=auth.GoogleMapsAuthService(folder,browser_factory=lambda p:auth.ManualLoginBrowser(p,verify_saved_first=False),poll_seconds=.005)
            service.start();service._thread.join(2)
            verifier.assert_not_called()
            self.assertEqual(service.status()['phase'],'failed')
            service.close()

    def test_late_positive_after_deadline_cannot_connect(self):
        import google_maps_auth as auth
        import time
        class Browser:
            def signed_in(self):time.sleep(.03);return True
            def close(self):pass
        with tempfile.TemporaryDirectory() as folder:
            service=auth.GoogleMapsAuthService(folder,browser_factory=lambda p:Browser(),timeout_seconds=.01)
            service.start();service._thread.join(2)
            self.assertEqual(service.status()['phase'],'failed')
            service.close()

    def test_waiting_message_explains_automatic_close_without_automation_claim(self):
        import server
        message=server.google_maps_auth_response(dict(phase='waiting'))['message']
        self.assertIn('автоматически',message)
        self.assertNotIn('автоматизированный',server.google_maps_auth_response(dict(phase='failed'))['message'])

    def test_native_success_closes_and_releases_before_headless_verification(self):
        import google_maps_auth as auth
        events=[]
        class Native:
            def __init__(self,profile):events.append('normal-open')
            def signed_in(self):events.append('native-positive');return True
            def close(self):events.append('native-close-released')
        class Verifier:
            def __init__(self,profile):events.append('headless-open')
            def signed_in(self):events.append('headless-positive');return True
            def close(self):events.append('headless-close')
        with tempfile.TemporaryDirectory() as folder,patch.object(auth,'NativeChrome',Native,create=True),patch.object(auth,'LoginBrowser',Verifier):
            service=auth.GoogleMapsAuthService(folder,browser_factory=lambda p:auth.ManualLoginBrowser(p,verify_saved_first=False),poll_seconds=.005)
            service.start();service._thread.join(2)
            self.assertTrue(service.status()['connected'])
            self.assertEqual(events,['normal-open','native-positive','native-close-released','headless-open','headless-positive','headless-close'])
            service.close()

    def test_manual_close_requires_saved_session_positive(self):
        import google_maps_auth as auth
        for positive in (False,True):
            events=[]
            class Native:
                def __init__(self,p):pass
                def signed_in(self):return False
                def is_closed(self):return True
                def close(self):events.append('release')
            class Verifier:
                def __init__(self,p):events.append('verify')
                def signed_in(self):return positive
                def close(self):events.append('verify-close')
            with tempfile.TemporaryDirectory() as folder,patch.object(auth,'NativeChrome',Native),patch.object(auth,'LoginBrowser',Verifier):
                service=auth.GoogleMapsAuthService(folder,browser_factory=lambda p:auth.ManualLoginBrowser(p,verify_saved_first=False),poll_seconds=.005,timeout_seconds=.04)
                service.start();service._thread.join(2)
                self.assertEqual(service.status()['connected'],positive)
                self.assertEqual(events,['release','verify','verify-close'])
                service.close()

    def test_no_account_waits_then_timeout_closes_without_verifier(self):
        import google_maps_auth as auth
        events=[]
        class Native:
            def __init__(self,p):pass
            def signed_in(self):return False
            def is_closed(self):return False
            def close(self):events.append('close')
        with tempfile.TemporaryDirectory() as folder,patch.object(auth,'NativeChrome',Native),patch.object(auth,'LoginBrowser') as verify:
            service=auth.GoogleMapsAuthService(folder,browser_factory=lambda p:auth.ManualLoginBrowser(p,verify_saved_first=False),poll_seconds=.005,timeout_seconds=.04)
            service.start();service._thread.join(2)
            self.assertEqual(service.status()['phase'],'failed')
            self.assertEqual(events,['close']);verify.assert_not_called()
            service.close()


class NativeOwnershipTests(unittest.TestCase):
    def test_normal_arguments_and_owned_positive_only(self):
        try:
            from google_maps_native import NativeChrome
        except ImportError:
            self.fail('native adapter missing')
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(Path(folder),backend=backend)
            self.assertIn('--force-renderer-accessibility',backend.args)
            self.assertIn('--new-window',backend.args)
            self.assertIn('--no-first-run',backend.args)
            self.assertFalse(any('debug' in a or 'automation' in a or 'stealth' in a for a in backend.args))
            self.assertFalse(browser.signed_in())
            backend.positive=True
            self.assertTrue(browser.signed_in())
            browser.close()
            self.assertEqual(backend.closed,[101])
            self.assertFalse(backend.alive)

    def test_exit_between_identity_and_roots_after_close_is_not_owner_change(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(folder,backend=backend,close_timeout=0)
            def close(hwnd):
                backend.closed.append(hwnd)
                def roots(profile):
                    backend.alive=False
                    return []
                backend.roots=roots
            backend.close_window=close
            browser.close()
            self.assertEqual(backend.closed,[101])
            self.assertFalse(backend.alive)

    def test_roots_mismatch_with_reused_pid_still_refuses_close(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(folder,backend=backend,close_timeout=0)
            def roots(profile):
                backend.identity=lambda pid:13.0
                return []
            backend.roots=roots
            with self.assertRaises(RuntimeError):browser.close()
            self.assertEqual(backend.closed,[])

    def test_multiple_profile_roots_fail_closed(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(folder,backend=backend,close_timeout=0)
            backend.roots=lambda profile:[(7,12.),(9,14.)]
            with self.assertRaises(RuntimeError):browser.signed_in()
            with self.assertRaises(RuntimeError):browser.close()
            self.assertEqual(backend.closed,[])

    def test_child_profile_process_must_release_even_when_root_exits(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(folder,backend=backend,close_timeout=0)
            backend.profile_busy=lambda profile:True
            with self.assertRaises(RuntimeError):browser.close()
            self.assertFalse(backend.alive)

    def test_wrong_window_pid_never_probes_or_closes(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(folder,backend=backend,close_timeout=0)
            backend.wrong=True
            with self.assertRaises(RuntimeError):browser.signed_in()
            with self.assertRaises(RuntimeError):browser.close()
            self.assertEqual(backend.closed,[])

    def test_existing_profile_is_not_launched_or_closed(self):
        from google_maps_native import NativeChrome
        backend=FakeNative();backend.alive=True
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):NativeChrome(folder,backend=backend)
            self.assertEqual(backend.args,[]);self.assertEqual(backend.closed,[])

    def test_launcher_exit_is_not_arbitrarily_rediscovered(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        backend.launch=lambda args:7
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):NativeChrome(folder,backend=backend)
            self.assertEqual(backend.closed,[])

    def test_reused_pid_and_changed_profile_fail_closed(self):
        from google_maps_native import NativeChrome
        for mode in ('pid','profile'):
            backend=FakeNative()
            with tempfile.TemporaryDirectory() as folder:
                browser=NativeChrome(folder,backend=backend,close_timeout=0)
                if mode=='pid':backend.identity=lambda pid:13.0
                else:backend.roots=lambda profile:[]
                with self.assertRaises(RuntimeError):browser.signed_in()
                with self.assertRaises(RuntimeError):browser.close()
                self.assertEqual(backend.closed,[])

    def test_profile_release_timeout_never_kills_or_claims_success(self):
        from google_maps_native import NativeChrome
        backend=FakeNative()
        with tempfile.TemporaryDirectory() as folder:
            browser=NativeChrome(folder,backend=backend,close_timeout=0)
            backend.close_window=lambda hwnd:backend.closed.append(hwnd)
            with self.assertRaises(RuntimeError):browser.close()
            self.assertEqual(backend.closed,[101]);self.assertTrue(backend.alive)


class WindowsBackendTests(unittest.TestCase):
    def test_exited_launched_process_is_absent_even_if_psutil_retains_identity(self):
        import google_maps_native_windows as native
        from types import SimpleNamespace
        backend=native.WindowsNative()
        backend.process=SimpleNamespace(pid=7,poll=lambda:0)
        with patch.object(native.psutil,'Process',return_value=SimpleNamespace(create_time=lambda:12.)):
            self.assertIsNone(backend.identity(7))
            self.assertEqual(backend.identity(8),12.)
        backend.process=SimpleNamespace(pid=7,poll=lambda:None)
        with patch.object(native.psutil,'Process',return_value=SimpleNamespace(create_time=lambda:12.)):
            self.assertEqual(backend.identity(7),12.)

    def test_trimmed_maps_address_needs_account_then_focused_https_proof(self):
        import google_maps_native_windows as native
        # Only helpers and controlled fake edits run: no window lookup or UIA provider.
        helpers=getattr(native,'ADDRESS_SCRIPT','')
        cases=r'''
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
function Check($display,$expanded,$account,$expected,$focus,$password=$false) {
  $edit=[pscustomobject]@{Current=[pscustomobject]@{IsPassword=$password};Value=$display;Expanded=$expanded;Focused=0}
  $edit | Add-Member ScriptMethod TryGetCurrentPattern {param($id,$pattern)
    $pattern.Value=[pscustomobject]@{Current=[pscustomobject]@{Value=$this.Value}};return $true
  }
  $edit | Add-Member ScriptMethod SetFocus {$this.Focused++;$this.Value=$this.Expanded}
  $result=Confirm-MapsAddress $edit $account
  if ($result -ne $expected -or $edit.Focused -ne $focus) {throw 'address verification contract failed'}
}
Check 'google.com/maps/?hl=ru' 'https://www.google.com/maps/?hl=ru' $true $true 1
Check 'www.google.com/maps' 'https://www.google.com/maps' $true $true 1
Check 'maps.google.com/maps/place/test' 'https://maps.google.com/maps/place/test' $true $true 1
Check 'google.com/maps' 'https://www.google.com/maps' $false $false 0
Check 'google.com/maps' 'google.com/maps' $true $false 1
Check 'google.com/maps' 'http://www.google.com/maps' $true $false 1
Check 'google.com/maps' 'https://www.google.com.evil/maps' $true $false 1
Check 'google.com/maps' 'https://www.google.com:444/maps' $true $false 1
Check 'google.com/maps' 'https://evil@www.google.com/maps' $true $false 1
Check 'google.com/maps' 'https://accounts.google.com/' $true $false 1
Check 'https://www.google.com/maps' '' $true $true 0
Check 'https://www.google.com/maps' '' $false $false 0
Check 'google.com/maps' 'https://www.google.com/maps' $true $false 0 $true
foreach ($url in @('accounts.google.com/','https://accounts.google.com/','http://www.google.com/maps','google.com.evil/maps','evil@google.com/maps','google.com:444/maps','google.com/mapsnot','google.com/maps/../../login','google.com\\maps',' google.com/maps','//google.com/maps')) {
  Check $url 'https://www.google.com/maps' $true $false 0
}
'address-contract-ok'
'''
        result=native.subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding;"+helpers+cases],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertIn('address-contract-ok',result.stdout)

    def test_probe_scans_document_account_before_any_focus_offline(self):
        import json
        import google_maps_native_windows as native
        # Execute the production probe with a controlled root, never FromHandle.
        script=native.PROBE_SCRIPT.replace(
            '$root=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]__HWND__)',
            '$root=$script:fakeRoot').replace('__PID__','7')
        setup=r'''
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding
$ErrorActionPreference='Stop'
$script:scan=$false
$script:edit=[pscustomobject]@{Current=[pscustomobject]@{IsPassword=$false;Name='Address and search bar'};Value=$display;Focused=0}
$script:edit | Add-Member ScriptMethod TryGetCurrentPattern {param($id,$pattern)
  $pattern.Value=[pscustomobject]@{Current=[pscustomobject]@{Value=$this.Value}};return $true
}
$script:edit | Add-Member ScriptMethod SetFocus {
  if (-not $script:scan) {throw 'focus preceded document scan'}
  $this.Focused++;$this.Value=$expanded
}
$script:toolbar=[pscustomobject]@{Kind='toolbar'}
$script:toolbar | Add-Member ScriptMethod FindAll {param($scope,$condition) return $script:edit}
$script:control=[pscustomobject]@{Current=[pscustomobject]@{IsOffscreen=$offscreen;Name=$label}}
$script:document=[pscustomobject]@{Kind='document';Current=[pscustomobject]@{IsPassword=$false}}
$script:document | Add-Member ScriptMethod TryGetCurrentPattern {param($id,$pattern)
  $pattern.Value=[pscustomobject]@{Current=[pscustomobject]@{Value=$docUrl}};return $true
}
$script:document | Add-Member ScriptMethod FindAll {param($scope,$condition) $script:scan=$true;return $script:control}
$script:fakeRoot=[pscustomobject]@{Current=[pscustomobject]@{ProcessId=7}}
$script:fakeRoot | Add-Member ScriptMethod FindAll {param($scope,$condition)
  if ($condition.Value -eq [System.Windows.Automation.ControlType]::ToolBar.Id) {return $script:toolbar}
  if ($condition.Value -eq [System.Windows.Automation.ControlType]::Document.Id) {return $script:document}
  throw 'unexpected search'
}
'''
        cases=[('google.com/maps/','Google Account: offline test',False,True,1),
               ('google.com/maps/','Аккаунт Google: offline test',False,True,1),
               ('google.com/maps/','Sign in',False,False,0),
               ('google.com/maps/','Google Account: offline test',True,False,0),
               ('accounts.google.com/','Google Account: offline test',False,False,0)]
        for display,label,offscreen,positive,focused,doc_url,expanded in [
                (*case,'','https://www.google.com/maps/') for case in cases]+[
                ('google.com/maps/','Google Account: offline test',False,True,0,'https://www.google.com/maps/','google.com/maps/'),
                ('google.com/maps/','Sign in',False,False,0,'https://www.google.com/maps/','google.com/maps/'),
                ('google.com/maps/','Google Account: offline test',True,False,0,'https://www.google.com/maps/','google.com/maps/'),
                ('google.com/maps/','Google Account: offline test',False,False,1,'http://www.google.com/maps/','google.com/maps/'),
                ('google.com/maps/','Google Account: offline test',False,False,1,'https://www.google.com.evil/maps/','google.com/maps/')]:
            with self.subTest(positive=positive,focused=focused,offscreen=offscreen,doc_url=doc_url):
                values="$display='"+display+"';$label='"+label+"';$offscreen=$"+str(offscreen).lower()+";$docUrl='"+doc_url+"';$expanded='"+expanded+"';"
                command=values+setup+script+";if ($script:edit.Focused -ne "+str(focused)+") {throw 'unexpected focus count'}"
                result=native.subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)
                self.assertEqual(json.loads(result.stdout),{'signed_in':positive})

    def test_inaccessible_chrome_command_line_blocks_launch(self):
        import google_maps_native_windows as native
        from types import SimpleNamespace
        process=SimpleNamespace(info=dict(pid=7,name='chrome.exe',cmdline=None,create_time=12.))
        with patch.object(native.psutil,'process_iter',return_value=[process]):
            with self.assertRaises(RuntimeError):native.WindowsNative().profile_busy(Path('fixed'))

    def test_powershell_script_parses_without_executing_uia(self):
        import google_maps_native_windows as native
        script=native.PROBE_SCRIPT.replace('__HWND__','101').replace('__PID__','7')
        literal="'"+script.replace("'","''")+"'"
        command="$tokens=$null;$errors=$null;[void][System.Management.Automation.Language.Parser]::ParseInput("+literal+",[ref]$tokens,[ref]$errors);if ($errors.Count) {$errors | ForEach-Object {$_.Message};exit 1};'parsed'"
        result=native.subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertIn('parsed',result.stdout)
        # Exercise the actual .NET condition constructors, without any window
        # lookup, UIA provider call, browser, or network.
        constructors='\n'.join(line for line in script.splitlines() if line.strip().startswith(('Add-Type ', '$ct=', '$buttons=', '$links=', '$condition=')))
        result=native.subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop';"+constructors+";if ($null -eq $condition) {exit 1};'conditions-ok'"],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertIn('conditions-ok',result.stdout)

    def test_native_probe_is_bounded_boolean_only_and_root_profile_filter(self):
        try:
            import google_maps_native_windows as native
        except ImportError:
            self.fail('Windows backend missing')
        from types import SimpleNamespace
        class Process:
            def __init__(self,pid,cmd):self.pid=pid;self.info=dict(pid=pid,name='chrome.exe',cmdline=cmd,create_time=12.)
        with tempfile.TemporaryDirectory() as folder:
            flag='--user-data-dir='+str(Path(folder).resolve())
            processes=[Process(7,['chrome.exe',flag]),Process(8,['chrome.exe','--type=renderer',flag]),Process(9,['chrome.exe','--user-data-dir=elsewhere'])]
            with patch.object(native.psutil,'process_iter',return_value=processes):
                backend=native.WindowsNative()
                self.assertEqual(backend.roots(Path(folder)),[(7,12.)])
                self.assertTrue(backend.profile_busy(Path(folder)))
            with patch.object(native.subprocess,'run',return_value=SimpleNamespace(stdout='{"signed_in":true}',returncode=0)) as run:
                self.assertTrue(backend.probe(101,7))
                command=run.call_args.args[0]
                self.assertIn('-Command',command)
                self.assertNotIn('-File',command)
                self.assertFalse(any('ExecutionPolicy' in x for x in command))
                self.assertLessEqual(run.call_args.kwargs['timeout'],4)
                script=command[-1]
                self.assertIn('ValuePattern',script)
                self.assertIn('Google Account:',script)
                self.assertNotIn('GetCurrentPattern([System.Windows.Automation.TextPattern]',script)
            for output in ('{"signed_in":"true"}','private@example.org','{}'):
                with patch.object(native.subprocess,'run',return_value=SimpleNamespace(stdout=output,returncode=0)):
                    self.assertFalse(backend.probe(101,7))


class FakeNative:
    def __init__(self):
        self.alive=False;self.positive=False;self.closed=[];self.args=[];self.wrong=False
    def roots(self,profile):return [(7,12.0)] if self.alive else []
    def launch(self,args):self.args=args;self.alive=True;return 7
    def chrome_path(self):return 'C:/Chrome/chrome.exe'
    def identity(self,pid):return 12.0 if self.alive else None
    def windows(self,pid):return [101] if self.alive else []
    def window_pid(self,hwnd):return 999 if self.wrong else 7
    def probe(self,hwnd,pid):return self.positive
    def close_window(self,hwnd):self.closed.append(hwnd);self.alive=False
    def profile_busy(self,profile):return self.alive


if __name__=='__main__':unittest.main()
