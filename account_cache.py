"""Bounded local own-profile observations, never authorization evidence on restore."""
import hashlib
import io
import json
import os
from pathlib import Path
import time
import uuid

MAX_IMAGE=262144

def safe_path(path):
    path=Path(path)
    for part in (path,*path.parents):
        try: attributes=getattr(os.lstat(part),'st_file_attributes',0)
        except FileNotFoundError: attributes=0
        if attributes & 0x400 or part.is_symlink(): raise ValueError('Redirected account path')
    return path

def atomic_write(path, data):
    path=safe_path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('xb') as out:
            out.write(data); out.flush(); os.fsync(out.fileno())
        safe_path(path)
        os.replace(temporary,path)
    finally: temporary.unlink(missing_ok=True)

def valid_png(data):
    if not isinstance(data,bytes) or len(data)>MAX_IMAGE or not data.startswith(b'\x89PNG\r\n\x1a\n'): return False
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as image:
            if image.format!='PNG' or not (0<image.width<=512 and 0<image.height<=512): return False
            image.verify()
        return True
    except Exception: return False

class OwnProfileCache:
    def __init__(self, path):
        self.path=Path(path)
        self.record={}
        self.restored=False
        try:
            file=safe_path(self.path/'own-profile.json')
            if file.stat().st_size>16384: raise ValueError('Oversized profile')
            value=json.loads(file.read_text(encoding='utf-8'))
            if isinstance(value,dict):
                self.record=self._clean(value)
                self.restored=bool(self.record)
        except (OSError,ValueError,TypeError): pass

    @staticmethod
    def _clean(value):
        result={}
        for key in ('name','username','phone','email'):
            v=value.get(key)
            if isinstance(v,str) and len(v)<=254 and not any(ord(c)<32 or ord(c)==127 for c in v): result[key]=v
        uid=value.get('user_id')
        if type(uid) is int and uid>0: result['user_id']=uid
        for key in ('last_verified','last_observed'):
            v=value.get(key)
            if type(v) in (int,float) and 0<v<1e12: result[key]=v
        result['session_saved']=value.get('session_saved') is True
        kind=value.get('avatar_kind')
        result['avatar_kind']=kind if kind in ('provider_photo','initials') else 'none'
        digest=value.get('avatar_revision')
        if isinstance(digest,str) and len(digest)==64 and all(c in '0123456789abcdef' for c in digest): result['avatar_revision']=digest
        return result

    def avatar(self):
        try:
            path=safe_path(self.path/'own-avatar.png')
            if path.stat().st_size>MAX_IMAGE: return None
            data=path.read_bytes()
            if valid_png(data) and hashlib.sha256(data).hexdigest()==self.record.get('avatar_revision'): return data
        except (OSError,ValueError): pass
        return None

    def decorate(self, state, image):
        state=dict(state)
        connected=state.get('phase')=='connected'
        if connected:
            record=self._clean(state)
            record['last_observed']=state.get('last_observed') or self.record.get('last_observed') or time.time()
            if state.get('identity_verified') is True:
                record['last_verified']=state.get('last_verified') or self.record.get('last_verified') or time.time()
            if valid_png(image):
                digest=hashlib.sha256(image).hexdigest()
                record['avatar_revision']=digest
                if record['avatar_kind']=='none': record['avatar_kind']='initials'
                if digest!=self.record.get('avatar_revision'): atomic_write(self.path/'own-avatar.png',image)
            else: record['avatar_kind']='none'
            if record!=self.record:
                atomic_write(self.path/'own-profile.json',json.dumps(record,ensure_ascii=True).encode())
                self.record=record
            self.restored=False
        for key,value in self.record.items():
            # A historical profile is not evidence of currently usable auth.
            # In particular, never replace an explicit provider False with cache.
            if key=='session_saved' and key in state: continue
            if not connected or key not in state: state[key]=value
        state['identity_verified']=connected and state.get('identity_verified') is True
        state['configured']=state.get('configured') is True
        state['restored']=self.restored
        state['stale']=bool(self.record.get('last_observed')) and not connected
        state['avatar_available']=self.avatar() is not None
        if not state['avatar_available']: state['avatar_kind']='none'; state['avatar_revision']=''
        state.setdefault('avatar_kind','none'); state.setdefault('avatar_revision','')
        state.setdefault('last_verified',None); state.setdefault('session_saved',False)
        return state
