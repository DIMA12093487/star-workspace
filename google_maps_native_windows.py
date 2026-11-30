"""Windows-only primitives. UIA emits one boolean, never identity or page text."""
import json
import os
from pathlib import Path
import subprocess
import psutil

# A bounded subprocess is required: UIA providers can hang inside FindAll.
# Read ValuePattern ONLY for the named address edit inside Chrome's toolbar.
# Account names stay inside PowerShell and are never returned/logged.
# Pure URL checks plus a narrow address-edit boundary, also exercised offline.
ADDRESS_SCRIPT=r'''
function Test-MapsUrl([string]$url,[bool]$display=$false) {
  if ($url -cne $url.Trim() -or $url.Contains('\')) { return $false }
  $uri=$null
  if (-not [Uri]::TryCreate($url,[UriKind]::Absolute,[ref]$uri)) { return $false }
  $hosts=@('www.google.com','maps.google.com')
  if ($display) { $hosts+=@('google.com') }
  return ($uri.Scheme -ceq 'https' -and $hosts -ccontains $uri.Host -and $uri.Port -eq 443 -and $uri.UserInfo -eq '' -and ($uri.AbsolutePath -ceq '/maps' -or $uri.AbsolutePath.StartsWith('/maps/',[StringComparison]::Ordinal)))
}
function Test-MapsCandidate([string]$url) {
  if (Test-MapsUrl $url) { return $true }
  if ($url -cnotmatch '^(www\.google\.com|maps\.google\.com|google\.com)/maps(?:/|[?#]|$)') { return $false }
  return (Test-MapsUrl ('https://'+$url) $true)
}
function Read-MapsAddress($edit) {
  if ($edit.Current.IsPassword) { return '' }
  $pattern=$null
  if ($edit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$pattern)) { return [string]$pattern.Current.Value }
  return ''
}
function Confirm-MapsAddress($edit,[bool]$account) {
  if (-not $account -or $edit.Current.IsPassword) { return $false }
  $url=Read-MapsAddress $edit
  if (Test-MapsUrl $url) { return $true }
  if (-not (Test-MapsCandidate $url)) { return $false }
  # Chrome elides HTTPS and sometimes www until its address edit is focused.
  # Never focus on auth pages or without a positive in-document account control.
  $edit.SetFocus()
  Start-Sleep -Milliseconds 100
  # A synthesized scheme is ONLY a focus gate, never HTTPS proof.
  return (Test-MapsUrl (Read-MapsAddress $edit))
}
'''

PROBE_SCRIPT=ADDRESS_SCRIPT+r'''
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]__HWND__)
$ok=$false
if ($root.Current.ProcessId -eq __PID__) {
  $scope=[System.Windows.Automation.TreeScope]::Descendants
  $ct=[System.Windows.Automation.AutomationElement]::ControlTypeProperty
  $toolbars=$root.FindAll($scope,(New-Object System.Windows.Automation.PropertyCondition($ct,[System.Windows.Automation.ControlType]::ToolBar)))
  $ru1=-join ([char[]](0x410,0x434,0x440,0x435,0x441,0x43d,0x430,0x44f,0x20,0x441,0x442,0x440,0x43e,0x43a,0x430,0x20,0x438,0x20,0x441,0x442,0x440,0x43e,0x43a,0x430,0x20,0x43f,0x43e,0x438,0x441,0x43a,0x430))
  $ru2=-join ([char[]](0x410,0x434,0x440,0x435,0x441,0x43d,0x430,0x44f,0x20,0x441,0x442,0x440,0x43e,0x43a,0x430,0x20,0x438,0x20,0x43f,0x43e,0x43b,0x435,0x20,0x43f,0x43e,0x438,0x441,0x43a,0x430))
  $address=$null
  foreach ($toolbar in $toolbars) {
    $edits=$toolbar.FindAll($scope,(New-Object System.Windows.Automation.PropertyCondition($ct,[System.Windows.Automation.ControlType]::Edit)))
    foreach ($edit in $edits) {
      if ($edit.Current.IsPassword) { continue }
      if (@('Address and search bar',$ru1,$ru2) -cnotcontains $edit.Current.Name) { continue }
      if (Test-MapsCandidate (Read-MapsAddress $edit)) { $address=$edit;break }
    }
    if ($null -ne $address) { break }
  }
  if ($null -ne $address) {
    $account=$false
    $prefix=-join ([char[]](0x410,0x43a,0x43a,0x430,0x443,0x43d,0x442,0x20,0x47,0x6f,0x6f,0x67,0x6c,0x65,0x3a))
    $documents=$root.FindAll($scope,(New-Object System.Windows.Automation.PropertyCondition($ct,[System.Windows.Automation.ControlType]::Document)))
    $buttons=New-Object System.Windows.Automation.PropertyCondition($ct,[System.Windows.Automation.ControlType]::Button)
    $links=New-Object System.Windows.Automation.PropertyCondition($ct,[System.Windows.Automation.ControlType]::Hyperlink)
    $condition=New-Object System.Windows.Automation.OrCondition($buttons,$links)
    foreach ($document in $documents) {
      foreach ($control in $document.FindAll($scope,$condition)) {
        if ($control.Current.IsOffscreen) { continue }
        $name=$control.Current.Name
        if ($name.StartsWith('Google Account:',[StringComparison]::Ordinal) -or $name.StartsWith($prefix,[StringComparison]::Ordinal)) { $account=$true;break }
      }
      if ($account) {
        # Chrome may keep eliding HTTPS even while its address edit is focused.
        # Read only this account-bearing document's URL, never page/identity text.
        $documentUrl=Read-MapsAddress $document
        if (Test-MapsUrl $documentUrl) { $ok=$true }
        break
      }
    }
    if (-not $ok) { $ok=Confirm-MapsAddress $address $account }
  }
}
@{signed_in=[bool]$ok} | ConvertTo-Json -Compress
'''


def _normalized(path):
    return os.path.normcase(os.path.abspath(path))


def _profile_argument(cmd):
    for index,arg in enumerate(cmd):
        if arg.startswith('--user-data-dir='):return arg.split('=',1)[1]
        if arg=='--user-data-dir' and index+1<len(cmd):return cmd[index+1]
    return None


class WindowsNative:
    def chrome_path(self):
        for base in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
            value=os.environ.get(base)
            if value:
                path=Path(value)/'Google/Chrome/Application/chrome.exe'
                if path.is_file():return str(path)
        raise RuntimeError('Installed Chrome not found')

    def _processes(self,profile,roots_only):
        result=[]
        for process in psutil.process_iter(['pid','name','cmdline','create_time']):
            try:
                info=process.info
                if (info['name'] or '').lower()!='chrome.exe':continue
                if not info['cmdline'] or info['create_time'] is None:
                    raise RuntimeError('Chrome process ownership unavailable')
                cmd=info['cmdline']
                arg=_profile_argument(cmd)
                if arg is None or _normalized(arg)!=_normalized(profile):continue
                if roots_only and any(a.startswith('--type=') or a=='--type' for a in cmd):continue
                result.append((info['pid'],info['create_time']))
            except (psutil.NoSuchProcess,psutil.AccessDenied):
                # Access-denied Chrome cannot safely establish profile freedom.
                raise RuntimeError('Chrome process ownership unavailable') from None
        return result

    def roots(self,profile):return self._processes(profile,True)
    def profile_busy(self,profile):return bool(self._processes(profile,False))

    def launch(self,args):
        self.process=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return self.process.pid

    def identity(self,pid):
        process=getattr(self,'process',None)
        if process is not None and process.pid==pid and process.poll() is not None:
            return None
        try:return psutil.Process(pid).create_time()
        except psutil.NoSuchProcess:return None

    def windows(self,pid):
        import win32gui
        result=[]
        def visit(hwnd,unused):
            if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd)=='Chrome_WidgetWin_1'
                    and self.window_pid(hwnd)==pid):result.append(hwnd)
        win32gui.EnumWindows(visit,None)
        return result

    def window_pid(self,hwnd):
        import win32process
        return win32process.GetWindowThreadProcessId(hwnd)[1]

    def close_window(self,hwnd):
        import win32gui,win32con
        win32gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0)

    def prepare_hidden_collection(self,profile):
        # Resolve dependencies BEFORE launching a headed browser; never fall back.
        import win32gui,win32con,win32process
        if os.name!='nt':raise RuntimeError('Hidden Chrome requires Windows')
        if self.profile_busy(profile):raise RuntimeError('Owned Chrome profile is busy')

    def hide_owned_windows(self,profile,owner=None):
        """Hide only top-level Chrome windows of one pinned profile root.

        No titles, UIA, page data or identity are inspected. ShowWindow occurs
        after launch, so this cannot promise an absolutely flash-free startup.
        """
        import win32gui,win32con
        roots=self.roots(profile)
        if len(roots)!=1 or (owner is not None and roots[0]!=owner):
            raise RuntimeError('Owned Chrome root could not be verified')
        owner=roots[0]
        for hwnd in self.windows(owner[0]):
            # Recheck process creation time AND exact profile before each write.
            if self.identity(owner[0])!=owner[1] or self.roots(profile)!=[owner]:
                raise RuntimeError('Owned Chrome root changed')
            if (not win32gui.IsWindow(hwnd) or self.window_pid(hwnd)!=owner[0]
                    or win32gui.GetClassName(hwnd)!='Chrome_WidgetWin_1'):
                raise RuntimeError('Owned Chrome window changed')
            win32gui.ShowWindow(hwnd,win32con.SW_HIDE)
            if win32gui.IsWindowVisible(hwnd):
                raise RuntimeError('Owned Chrome window could not be hidden')
        return owner

    def probe(self,hwnd,pid):
        script=PROBE_SCRIPT.replace('__HWND__',str(int(hwnd))).replace('__PID__',str(int(pid)))
        powershell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        try:
            result=subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',script],
                capture_output=True,text=True,timeout=4,creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode!=0:return False
            data=json.loads(result.stdout)
            return type(data) is dict and set(data)=={'signed_in'} and data['signed_in'] is True
        except (subprocess.TimeoutExpired,ValueError,OSError):return False
