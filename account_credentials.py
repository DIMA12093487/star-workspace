"""Current-Windows-user DPAPI storage. No plaintext fallback or automatic reads."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
from account_cache import safe_path, atomic_write

class _Blob(ctypes.Structure):
    _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]

def _crypt(data, entropy, decrypt=False):
    if os.name!='nt': raise ValueError('Protected credential storage requires Windows')
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p]; kernel.LocalFree.restype=ctypes.c_void_p
    source_buffer=ctypes.create_string_buffer(data)
    entropy_buffer=ctypes.create_string_buffer(entropy)
    source=_Blob(len(data),ctypes.cast(source_buffer,ctypes.POINTER(ctypes.c_ubyte)))
    salt=_Blob(len(entropy),ctypes.cast(entropy_buffer,ctypes.POINTER(ctypes.c_ubyte)))
    result=_Blob()
    function=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes=[ctypes.POINTER(_Blob),ctypes.c_void_p,ctypes.POINTER(_Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(_Blob)]
    function.restype=wintypes.BOOL
    try:
        if not function(ctypes.byref(source),None,ctypes.byref(salt),None,None,1,ctypes.byref(result)):
            raise ValueError('Protected credentials unavailable')
        return ctypes.string_at(result.pbData,result.cbData)
    finally:
        ctypes.memset(source_buffer,0,len(source_buffer))
        if result.pbData:
            ctypes.memset(result.pbData,0,result.cbData)
            kernel.LocalFree(result.pbData)

class CredentialStore:
    def __init__(self,slot):
        self.path=Path(slot)/'credentials.dpapi'
        self.entropy=hashlib.sha256(('repustar-mail-v1:'+str(Path(slot).absolute()).casefold()).encode()).digest()
    def exists(self):
        try: return safe_path(self.path).is_file()
        except ValueError: return False
    def save(self,value):
        data=json.dumps(value,ensure_ascii=True).encode()
        if len(data)>16384: raise ValueError('Oversized credentials')
        atomic_write(self.path,_crypt(data,self.entropy))
    def load(self):
        path=safe_path(self.path)
        if path.stat().st_size>32768: raise ValueError('Invalid protected credentials')
        try:
            value=json.loads(_crypt(path.read_bytes(),self.entropy,True))
            if not isinstance(value,dict): raise ValueError()
            return value
        except (ValueError,UnicodeError): raise ValueError('Protected credentials unavailable') from None
    def forget(self): safe_path(self.path).unlink(missing_ok=True)
