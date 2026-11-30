"""Read only the explicit modern own Profile drawer; never the chat DOM."""
import base64
import re

_SCRIPT=r'''root=>{
 const panel=root.matches('[data-testid="profile-drawer"]')?root:root.querySelector('[data-testid="profile-drawer"]');
 if(!panel)return null;
 const header=panel.querySelector('[data-testid="profile-drawer-header"]');
 if(!header||!Array.from(header.querySelectorAll('span')).some(e=>['Profile','Профиль'].includes(e.textContent.trim())))return null;
 const data={};
 const fields={name:['Your name','Ваше имя','Name','Имя','Business name','Название компании'],phone:['Phone number','Номер телефона'],username:['Username','Имя пользователя']};
 for(const [key,labels] of Object.entries(fields)){
  const label=Array.from(panel.querySelectorAll('span,label')).find(e=>e.children.length===0&&labels.includes(e.textContent.trim()));
  if(label&&label.nextElementSibling)data[key]=label.nextElementSibling.textContent.trim();
 }
 if(!data.name){
  const info=panel.querySelector('[data-testid="profile-business-information"]');
  const hero=info?.previousElementSibling;
  // Observed Business hero: own photo picker followed by the account name.
  if(hero?.querySelector('[data-testid="profile-pic-picker"]')){
   const name=hero.querySelector(':scope > div:last-child > div > div:first-child');
   if(name&&!name.querySelector('button,input,[contenteditable="true"]'))data.name=name.textContent.trim();
  }
 }
 return data;
}'''


def collect(panel, remaining):
    raw=panel.evaluate(_SCRIPT,timeout=remaining())
    if raw is None:
        return None
    data={}
    for key,limit in (('name',200),('phone',30),('username',64)):
        value=raw.get(key)
        if not isinstance(value,str) or not value or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
            continue
        if key=='phone' and not re.fullmatch(r'\+?[\d ()\-\u00a0]{6,30}',value):
            continue
        if key=='username':
            value=value.removeprefix('@')
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.]{0,63}',value):
                continue
        data[key]=value
    if not data:
        return {},None
    png=None
    avatar=panel.locator('[data-testid="profile-pic-picker"] img').first
    if avatar.count():
        try:
            encoded=avatar.evaluate('''async (img,budget)=>{
             if(!img.complete||!img.naturalWidth)return null;
             const size=Math.min(256,img.naturalWidth,img.naturalHeight);
             const c=document.createElement('canvas');c.width=size;c.height=size;
             const ctx=c.getContext('2d');ctx.drawImage(img,0,0,size,size);
             try{return c.toDataURL('image/png')}catch(err){
              // A normal no-crossorigin <img> taints canvas even if its CDN
              // supports CORS. Re-fetch only this own photo using normal CORS,
              // no cookies, no disabled browser security, never expose its URL.
              const url=new URL(img.currentSrc);
              if(url.protocol!=='https:'||!(/(^|\\.)whatsapp\\.(net|com)$/i).test(url.hostname))return null;
              const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),Math.min(2500,budget));
              try{
               const response=await fetch(url.href,{mode:'cors',credentials:'omit',signal:controller.signal});
               if(!response.ok)return null;const blob=await response.blob();
               if(blob.size>2000000||!blob.type.startsWith('image/'))return null;
               const bitmap=await createImageBitmap(blob);const out=document.createElement('canvas');out.width=size;out.height=size;
               out.getContext('2d').drawImage(bitmap,0,0,size,size);bitmap.close();return out.toDataURL('image/png');
              }finally{clearTimeout(timer)}
             }
            }''',remaining(),timeout=remaining())
            if isinstance(encoded,str) and encoded.startswith('data:image/png;base64,') and len(encoded)<400000:
                candidate=base64.b64decode(encoded.split(',',1)[1],validate=True)
                from account_cache import valid_png
                if valid_png(candidate):png=candidate
        except Exception:
            # Missing/CORS-limited own photo is not authorization failure.
            pass
    remaining()
    return dict(data,profile_observed=True),png
