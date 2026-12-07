/* Account-only workspace; the host owns routing, visibility and navigation. */
(function(global){
'use strict';
const names={telegram:'Telegram',whatsapp:'WhatsApp',email:'Почта',vk:'VK'};
const phases={waiting:'завершите вход в окне сервиса',verifying:'проверка аккаунта…',disconnected:'Оффлайн',starting:'подключение…',checking:'проверка…',qr_ready:'отсканируйте qr',password_required:'нужен пароль',connected:'Онлайн',expired:'Оффлайн · Время входа истекло',failed:'Оффлайн · Не удалось подключить',error:'Оффлайн · Не удалось подключить',unavailable:'Статус недоступен',cancelled:'Оффлайн'};
const commonActive=new Set(['starting','checking','qr_ready','password_required','waiting','verifying']);
function mount(doc,options={}){
 const root=doc.getElementById('account-connections');if(!root)return null;
 const provider=options.provider;if(!Object.hasOwn(names,provider))throw new Error('unknown account provider');
 const active=provider==='vk'?new Set([...commonActive,'manual_required']):commonActive;
 root.__accountWorkspace?.destroy();
 const win=options.window||doc.defaultView||global,fetcher=options.fetch||win.fetch.bind(win);
 const base='/api/account-connections/'+provider+'/accounts',records=new Map(),controllers=new Set(),urls=new Set(),removedIds=new Set();
 let disposed=false,paused=false,lifecycle=0,listBusy=false,listEpoch=0,interval=null;
 const el=(tag,text,cls)=>{const n=doc.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;};
 const button=(text,fn)=>{const n=el('button',text);n.type='button';n.onclick=fn;return n;};
 const chrome=root.querySelector(':scope > .app-header');root.replaceChildren(...(chrome?[chrome]:[]));root.classList.add('account-workspace');
 const heading=el('header','','aw-heading'),add=button('Добавить аккаунт',create);add.className='aw-primary';heading.append(el('h2',names[provider]),add);
 const notice=el('p','','aw-notice');notice.setAttribute('role','status');const list=el('div','','aw-list');heading.querySelector('h2').id='account-connections-title';root.append(heading,notice,list);
 const alive=()=>!disposed&&!paused;
 async function request(path,method='GET',body,blob=false,retry=true){
  const controller=new win.AbortController();controllers.add(controller);let timer;
  try{
   const timeout=new Promise((_,reject)=>{timer=win.setTimeout(()=>{controller.abort();reject(new Error());},15000);});
   return await Promise.race([timeout,(async()=>{const r=await fetcher(path,{method,headers:{'X-Repustar-Request':'1','Content-Type':'application/json'},credentials:'same-origin',mode:'same-origin',redirect:'error',cache:'no-store',signal:controller.signal,...(body===undefined?{}:{body:JSON.stringify(body)})});if(!r.ok)throw new Error(r.status===409?'conflict':'request:'+r.status);return blob?r.blob():r.json();})()]);
  }catch(e){
   if(controller.signal.aborted)throw new Error('время ожидания истекло — панель отвечает дольше 15 секунд');
   if(e.message==='conflict')throw new Error('Название изменено в другой вкладке. Отмените правку и попробуйте снова.');
   if(String(e.message).startsWith('request:'))throw new Error('Ошибка панели (код '+String(e.message).slice(8)+'). Если включён VPN/прокси — отключи его для 127.0.0.1 и попробуйте снова.');
   if(retry&&!paused){await new Promise(r=>win.setTimeout(r,1500));return request(path,method,body,blob,false);}
   throw new Error('Панель недоступна. Если включён VPN/прокси — отключи его для 127.0.0.1 (localhost), обнови вкладку (F5) и попробуйте снова.');
  }
  finally{win.clearTimeout(timer);controllers.delete(controller);}
 }
 function dropImage(rec,cls){const cached=rec.images?.get(cls);if(cached){cached.img.remove();win.URL.revokeObjectURL(cached.url);urls.delete(cached.url);rec.images.delete(cls);}rec.wanted?.delete(cls);}
 function revoke(rec){rec.imageLife=(rec.imageLife||0)+1;for(const cls of rec.images?.keys()||[])dropImage(rec,cls);rec.wanted?.clear();}
 async function image(rec,path,cls,alt,epoch){
  const key=path+':'+(cls==='aw-qr'?(rec.data.qr_revision||rec.data.expires_at||0):(rec.data.avatar_revision||0)),life=rec.imageLife||0;
  const attach=img=>{if(cls==='aw-avatar')rec.node.querySelector('.aw-identity').prepend(img);else rec.node.append(img);};
  rec.wanted.set(cls,key);const cached=rec.images.get(cls);
  if(cached)attach(cached.img); // Keep the decoded QR visible while its replacement loads.
  if(cached?.key===key)return;
  if(rec.pendingImages.get(cls)===key)return;rec.pendingImages.set(cls,key);
  let u;
  try{const blob=await request(path,'GET',undefined,true);if(!alive()||rec.epoch!==epoch||rec.imageLife!==life||rec.wanted.get(cls)!==key)return;if(blob.type!=='image/png')throw new Error();
   u=win.URL.createObjectURL(blob);const img=el('img','',cls);img.alt=alt;img.src=u;await img.decode();if(!img.naturalWidth)throw new Error();
   if(!alive()||rec.epoch!==epoch||rec.imageLife!==life||rec.wanted.get(cls)!==key){win.URL.revokeObjectURL(u);return;}
   dropImage(rec,cls);rec.wanted.set(cls,key);urls.add(u);rec.images.set(cls,{key,img,url:u});attach(img);
  }catch(_){if(u)win.URL.revokeObjectURL(u);if(alive()&&cls==='aw-qr'&&rec.data.phase==='qr_ready'&&!rec.node.querySelector('.aw-qr-error'))rec.node.append(el('p','не удалось загрузить qr — повторяем…','aw-error aw-qr-error'));}
  finally{if(rec.pendingImages.get(cls)===key)rec.pendingImages.delete(cls);}
 }
 function field(form,label,type='text',value=''){
  const wrap=el('label',label),input=el('input');input.type=type;input.value=value;input.required=true;input.autocomplete=type==='password'?'new-password':'off';wrap.append(input);form.append(wrap);return input;
 }
 function authForm(rec,twoFactor){
  const epoch=rec.epoch,form=el('form','','aw-form');form.autocomplete='off';const fields={};
  fields.password=field(form,'облачный пароль','password');
  const submit=button(twoFactor?'подтвердить':'подключить');submit.type='submit';submit.disabled=rec.busy||rec.cancelling;form.append(submit);
  form.onsubmit=e=>{e.preventDefault();if(!alive()||!form.isConnected||epoch!==rec.epoch||rec.busy||rec.cancelling||!form.reportValidity())return;
   const body={};for(const [key,input] of Object.entries(fields))body[key]=key.endsWith('_port')?Number(input.value):input.value;
   fields.password.value='';act(rec,twoFactor?'password':'start',body);
  };
  rec.node.append(form);
 }
 function yandexMailForm(rec,section){
  const a=rec.data,form=el('form','','aw-form aw-yandex-form');form.autocomplete='off';
  form.append(el('p','Подключение через пароль приложения Яндекса, не обычный пароль аккаунта. В настройках Почты разрешите IMAP и пароли приложений.','aw-notice'));
  const help=el('a','Создать пароль приложения в Яндекс ID');help.href='https://id.yandex.ru/security/app-passwords';help.target='_blank';help.rel='noopener noreferrer';form.append(help);
  const email=field(form,'Почта','email',rec.emailDraft?.email||''),password=field(form,'Пароль приложения','password');
  email.oninput=()=>{rec.emailDraft={...(rec.emailDraft||{}),email:email.value};};
  const rememberLabel=el('label','','aw-remember'),remember=el('input');remember.type='checkbox';remember.checked=rec.remember!==false;remember.onchange=()=>{rec.remember=remember.checked;};rememberLabel.append(remember,el('span','Сохранять подключение на этом компьютере'));form.append(rememberLabel);
  form.append(el('p','Проверяется вход по IMAP/SMTP через TLS. Письма не читаются и не отправляются. Сохранённое подключение защищено учётной записью Windows.','aw-notice'));
  const submit=button('Подключить Яндекс Почту');submit.type='submit';submit.disabled=rec.busy||rec.cancelling||a.manual_supported!==true;form.append(submit);
  if(a.manual_supported!==true)form.append(el('p','Подключение по паролю приложения недоступно на сервере.','aw-notice'));
  form.onsubmit=e=>{e.preventDefault();if(!alive()||rec.busy||rec.cancelling||!form.isConnected||!form.reportValidity()||a.manual_supported!==true)return;const body={method:'manual',email:email.value.trim(),password:password.value,remember:remember.checked===true,imap_host:'imap.yandex.ru',imap_port:993,smtp_host:'smtp.yandex.ru',smtp_port:465};password.value='';act(rec,'start',body);};
  section.append(form);
 }
 function mailruMailForm(rec,section){
  const a=rec.data,form=el('form','','aw-form aw-mailru-form');form.autocomplete='off';
  form.append(el('p','Нужен пароль для внешнего приложения Mail.ru, не обычный пароль ящика. При создании выберите «Полный доступ к Почте» для проверки IMAP и SMTP. Панель не читает и не отправляет письма.','aw-notice'));
  const help=el('a','Создать пароль приложения Mail.ru');help.href='https://account.mail.ru/user/2-step-auth/passwords/';help.target='_blank';help.rel='noopener noreferrer';form.append(help);
  const email=field(form,'Почта','email',rec.emailDraft?.email||''),password=field(form,'Пароль приложения','password');
  email.oninput=()=>{rec.emailDraft={...(rec.emailDraft||{}),email:email.value};};
  const rememberLabel=el('label','','aw-remember'),remember=el('input');remember.type='checkbox';remember.checked=rec.remember!==false;remember.onchange=()=>{rec.remember=remember.checked;};rememberLabel.append(remember,el('span','Сохранять подключение на этом компьютере'));form.append(rememberLabel);
  form.append(el('p','Серверы Mail.ru настроены автоматически. Проверяется только авторизация по защищённому соединению. Сохранённый пароль защищён учётной записью Windows.','aw-notice'));
  const submit=button('Подключить Mail.ru');submit.type='submit';submit.disabled=rec.busy||rec.cancelling||a.manual_supported!==true;form.append(submit);
  if(a.manual_supported!==true)form.append(el('p','Подключение по паролю приложения недоступно на сервере.','aw-notice'));
  form.onsubmit=e=>{e.preventDefault();if(!alive()||rec.busy||rec.cancelling||!form.isConnected||!form.reportValidity()||a.manual_supported!==true)return;const body={method:'manual',email:email.value.trim(),password:password.value,remember:remember.checked===true,imap_host:'imap.mail.ru',imap_port:993,smtp_host:'smtp.mail.ru',smtp_port:465};password.value='';act(rec,'start',body);};
  section.append(form);
 }
 function emailPicker(rec){
  const a=rec.data,section=el('section','','aw-email-picker');section.setAttribute('aria-label','Способ подключения');
  const choices=Array.isArray(a.oauth_providers)&&a.oauth_providers.length?a.oauth_providers:[{id:'google',name:'Google / Gmail',available:false},{id:'yandex',name:'Яндекс Почта',available:false},{id:'mailru',name:'Mail.ru',available:false}];
  const row=el('div','','aw-method-row'),label=el('label','Сервис почты','aw-service-label'),select=el('select','','aw-service-select');
  select.append(new win.Option('Выберите сервис',''));for(const choice of choices)select.append(new win.Option(choice.name,choice.id));
  select.value=rec.emailMode==='manual'?'':rec.emailMode||'';select.disabled=rec.busy||rec.cancelling;
  select.onchange=()=>{rec.emailMode=select.value;rec.error='';render(rec);};label.append(select);row.append(label);
  const manual=button('Подключить вручную',()=>{rec.emailMode='manual';rec.error='';render(rec);});manual.disabled=rec.busy||rec.cancelling;manual.className='aw-manual-choice';manual.setAttribute('aria-pressed',String(rec.emailMode==='manual'));row.append(manual);section.append(row);
  if(rec.emailMode==='manual'){
   const form=el('form','','aw-form aw-manual-form');form.autocomplete='off';const draft=rec.emailDraft||{},fields={};
   const presets=a.manual_presets||{google:{imap_host:'imap.gmail.com',smtp_host:'smtp.gmail.com',imap_port:993,smtp_port:465},yandex:{imap_host:'imap.yandex.ru',smtp_host:'smtp.yandex.ru',imap_port:993,smtp_port:465},mailru:{imap_host:'imap.mail.ru',smtp_host:'smtp.mail.ru',imap_port:993,smtp_port:465}};
   const presetLabel=el('label','Настройки сервиса'),preset=el('select');preset.append(new win.Option('Свой сервер',''));for(const [id,text] of [['google','Gmail'],['yandex','Яндекс Почта'],['mailru','Mail.ru']])if(presets[id])preset.append(new win.Option(text,id));preset.value=rec.emailPreset||'';presetLabel.append(preset);form.append(presetLabel);
   fields.email=field(form,'Почта','email',draft.email||'');fields.password=field(form,'Пароль приложения','password');
   fields.imap_host=field(form,'Сервер IMAP','text',draft.imap_host||'');fields.imap_port=field(form,'Порт IMAP','number',draft.imap_port||993);fields.imap_port.readOnly=true;
   fields.smtp_host=field(form,'Сервер SMTP','text',draft.smtp_host||'');
   const portLabel=el('label','Порт SMTP'),port=el('select');for(const value of [465,587])port.append(new win.Option(String(value),String(value)));port.value=String(draft.smtp_port||465);portLabel.append(port);form.append(portLabel);fields.smtp_port=port;
   for(const [key,input] of Object.entries(fields))if(key!=='password')input.oninput=()=>{rec.emailDraft={...(rec.emailDraft||{}),[key]:input.value};};
   preset.onchange=()=>{rec.emailPreset=preset.value;const values=presets[preset.value];if(values)for(const key of ['imap_host','imap_port','smtp_host','smtp_port']){fields[key].value=String(values[key]);rec.emailDraft={...(rec.emailDraft||{}),[key]:values[key]};}};
   const rememberLabel=el('label','','aw-remember'),remember=el('input');remember.type='checkbox';remember.checked=rec.remember===true;remember.onchange=()=>{rec.remember=remember.checked;};rememberLabel.append(remember,el('span','Запомнить подключение на этом компьютере'));form.append(rememberLabel);
   form.append(el('p','IMAP: TLS · SMTP: TLS (465) или STARTTLS (587). Проверяется авторизация, без чтения и отправки писем.','aw-notice'));
   const submit=button('Подключить');submit.type='submit';submit.disabled=rec.busy||rec.cancelling||a.manual_supported!==true;form.append(submit);
   if(a.manual_supported!==true)form.append(el('p','Ручное подключение пока недоступно на сервере.','aw-notice'));
   form.onsubmit=e=>{e.preventDefault();if(!alive()||rec.busy||rec.cancelling||!form.isConnected||!form.reportValidity()||a.manual_supported!==true)return;const body={method:'manual',remember:remember.checked===true};for(const [key,input] of Object.entries(fields))body[key]=key.endsWith('_port')?Number(input.value):input.value;fields.password.value='';act(rec,'start',body);};
   section.append(form);
  }else{
   const choice=choices.find(c=>c.id===rec.emailMode);
   if(choice?.id==='yandex'&&choice.available!==true)yandexMailForm(rec,section);
   else if(choice?.id==='mailru')mailruMailForm(rec,section);
   else if(choice){const login=button('Войти через '+choice.name,()=>emailLogin(rec,choice.id));login.disabled=choice.available!==true||rec.busy||rec.cancelling;login.className='aw-primary';section.append(login);if(choice.available!==true)section.append(el('p',choice.reason||'Вход через этот сервис пока не настроен.','aw-notice'));}
  }
  rec.node.append(section);
 }
 function render(rec){
  const a=rec.data,c=rec.node,savedManual=provider==='email'&&a.method==='manual'&&a.session_saved===true&&a.configured===true;if(a.phase!=='qr_ready')dropImage(rec,'aw-qr');if(!a.avatar_url||a.avatar_kind!=='provider_photo')dropImage(rec,'aw-avatar');for(const input of c.querySelectorAll('input[type=password]'))input.value='';c.replaceChildren();c.dataset.phase=a.phase||'disconnected';c.dataset.stale=String(!!rec.transportError||a.stale===true||a.restored===true);
  const identity=el('div','','aw-identity'),initials=a.name?String(a.name).trim().split(/\s+/).slice(0,2).map(x=>x[0]).join(''):'?';
  const avatar=el('span',initials,'aw-initials');avatar.setAttribute('role','img');avatar.setAttribute('aria-label','Инициалы — фото профиля отсутствует');identity.append(avatar);
  const detail=el('div','','aw-details'),title=el('div','','aw-title'),useName=provider==='vk'||provider==='whatsapp';title.append(el('h2',a.label||(useName&&a.name)||'Новый аккаунт'));
  const edit=button('Изменить название',()=>{rec.editing=true;rec.labelDraft=a.label||'';rec.labelRevision=a.revision||0;render(rec);});edit.className='aw-edit';edit.disabled=rec.busy||rec.cancelling;title.append(edit);detail.append(title);
  if(rec.editing){const form=el('form','','aw-form aw-label-form'),input=field(form,'Рабочее название','text',rec.labelDraft);input.maxLength=120;input.oninput=()=>{rec.labelDraft=input.value;};const save=button('Сохранить');save.type='submit';save.disabled=rec.busy||rec.cancelling;const cancel=button('Отмена',()=>{rec.editing=false;rec.error='';render(rec);refresh();});cancel.disabled=rec.busy;form.append(save,cancel);form.onsubmit=e=>{e.preventDefault();if(form.isConnected&&form.reportValidity())act(rec,'label',{label:input.value.trim(),revision:rec.labelRevision});};detail.append(form);}
  if(a.name&&(!useName||a.label&&a.label!==a.name))detail.append(el('p',String(a.name),'aw-profile-name'));for(const key of ['phone','username','email'])if(a[key]){const value=String(a[key]);const displayed=key==='phone'&&provider!=='whatsapp'?value.slice(0,2)+'•••'+value.slice(-4):key==='username'&&!value.startsWith('@')?'@'+value:value;detail.append(el('p',displayed,key==='phone'?'aw-phone':key==='username'?'aw-username':''));}identity.append(detail);c.append(identity);
  const needsCheck=!active.has(a.phase)&&(a.stale===true||a.restored===true||a.phase==='disconnected'&&(a.session_saved===true||a.configured===true));
  const phaseText=needsCheck?'Оффлайн · Требует проверки':(provider==='vk'&&a.phase==='manual_required'?'Завершите вход в окне VK':phases[a.phase]||'Статус недоступен');const status=el('p',rec.transportError?'Статус недоступен · последнее состояние: '+phaseText:provider==='email'?phaseText.charAt(0).toUpperCase()+phaseText.slice(1):phaseText,'aw-phase');status.setAttribute('role','status');c.append(status);if(rec.transportError)c.append(el('p',rec.transportError,'aw-error aw-transport-error'));if(rec.error)c.append(el('p',rec.error,'aw-error'));
  const readout=el('div','','aw-readout');if(a.session_saved===true)readout.append(el('span','Подключение сохранено'));if(a.restored===true)readout.append(el('span','Профиль из сохранённых данных'));const time=a.last_verified||a.last_observed;if(typeof time==='number'&&Number.isFinite(time)&&time>0)readout.append(el('span',(a.last_verified?'Проверено: ':'Наблюдалось: ')+new Date(time*1000).toLocaleString('ru-RU')));if(provider==='email'&&a.phase==='connected')readout.append(el('span',a.method==='manual'?'Чтение и отправка писем отключены':'Подтверждена личность, не доступ к письмам'));if(a.error_stage){const stages={imap_connect:'Соединение IMAP',imap_auth:'Авторизация IMAP',smtp_connect:'Соединение SMTP',smtp_tls:'Защищённое соединение SMTP',smtp_auth:'Авторизация SMTP',credential_store:'Сохранение подключения'};readout.append(el('span',stages[a.error_stage]||'Проверка подключения не завершена'));}if(readout.childNodes.length)c.append(readout);
  const actions=el('div','','aw-actions');c.append(actions);
  if((a.phase!=='connected'||needsCheck)&&provider!=='email'){const start=button(a.session_saved===true?'Восстановить подключение':provider==='vk'?'Подключить':'подключить',()=>act(rec,'start',{}));start.disabled=rec.busy||active.has(a.phase)||rec.cancelling;actions.append(start);}
  if(savedManual){
   c.append(el('p','Пароль приложения сохранён в защищённом хранилище Windows. Повторно вводить его не нужно — нажмите «Проверить подключение».','aw-notice'));
   const check=button('Проверить подключение',()=>act(rec,'recheck',{}));check.disabled=rec.busy||rec.cancelling||active.has(a.phase);actions.append(check);
   const settings=button(rec.editConnection?'Скрыть настройки':'Изменить подключение',()=>{rec.editConnection=!rec.editConnection;rec.emailDraft={...(rec.emailDraft||{}),email:rec.emailDraft?.email||a.email||''};render(rec);});settings.disabled=rec.busy||rec.cancelling||active.has(a.phase);actions.append(settings);
  }
  if(provider==='email'&&a.method==='oauth'&&(a.configured===true||a.phase==='connected')){const google=(a.oauth_providers||[]).find(p=>p.id==='google'),check=button('Проверить подключение',()=>emailLogin(rec,'google'));check.title='Повторно подтвердить вход в официальном окне Google. Доступ к письмам не запрашивается.';check.disabled=google?.available!==true||rec.busy||rec.cancelling||active.has(a.phase);actions.append(check);}
  if(a.phase==='password_required'&&provider==='telegram')authForm(rec,true);
  if(provider==='email'&&!active.has(a.phase)&&((a.phase!=='connected'&&!savedManual)||rec.editConnection===true))emailPicker(rec);
  if(active.has(a.phase)||rec.busy||rec.uncertain){const cancel=button('отменить',()=>act(rec,'cancel',{}));cancel.disabled=rec.cancelling;actions.append(cancel);}
  const remove=button(provider==='email'?'Удалить аккаунт':'удалить аккаунт',()=>removeAccount(rec));remove.className='aw-delete';remove.disabled=rec.cancelling;actions.append(remove);if(provider==='email')c.append(actions);
  if(provider==='whatsapp'){
   if(a.phase==='qr_ready')c.append(el('p','Откройте WhatsApp на телефоне → Связанные устройства → Привязать устройство.','aw-notice'));
   else if(typeof a.message==='string'&&a.message)c.append(el('p',a.message,['error','failed','expired'].includes(a.phase)?'aw-error':'aw-notice'));
  }
  if(provider==='vk'){
   if(['checking','qr_ready'].includes(a.phase)){
    const show=button('Завершить вход в VK',()=>showVK(rec));show.disabled=rec.busy||rec.cancelling||rec.showing===true;actions.append(show);
    c.append(el('p','Код вводится только в официальном окне VK. Эта кнопка не начинает новый вход.','aw-notice'));
   }
   if(rec.vkWindowNote&&['checking','qr_ready'].includes(a.phase))c.append(el('p',rec.vkWindowNote,'aw-notice'));
   c.append(el('p','Личный аккаунт VK: только вход. Диалоги не читаются, отправка сообщений отключена. Подключение сохраняется в отдельном профиле Chrome на этом компьютере.','aw-notice'));
   if(a.phase==='qr_ready')c.append(el('p','Отсканируйте QR приложением VK на телефоне и подтвердите вход в свой аккаунт.','aw-notice'));
   else if(a.phase!=='connected')c.append(el('p','Нажмите «Подключить» для официального входа VK. Если потребуется дополнительное подтверждение, завершите его только в официальном окне VK. Не отправляйте пароль или код в чат и не вводите их в панели.','aw-notice'));
   if(typeof a.message==='string'&&a.message)c.append(el('p',a.message,['error','expired'].includes(a.phase)?'aw-error':'aw-notice'));
  }
  if(a.phase==='qr_ready')image(rec,rec.path+'/qr.png','aw-qr','qr для входа',rec.epoch);
  if(a.avatar_kind==='provider_photo'&&a.avatar_url)try{const u=new win.URL(a.avatar_url,win.location.href);if(u.origin===win.location.origin&&u.pathname===rec.path+'/avatar'&&!u.username&&!u.password)image(rec,u.pathname,'aw-avatar','Фото собственного профиля '+names[provider],rec.epoch);}catch(_){}
 }
 function upsert(a){
  if(!a||typeof a.id!=='string'||!a.id||removedIds.has(a.id)||provider==='vk'&&(!/^[a-f0-9]{32}$/.test(a.id)||a.provider!==undefined&&a.provider!=='vk'))return;let rec=records.get(a.id);
  if(!rec){const node=el('article','','aw-card');node.dataset.accountId=a.id;rec={data:{},node,path:base+'/'+encodeURIComponent(a.id),epoch:0,busy:false,cancelling:false,images:new Map(),wanted:new Map(),pendingImages:new Map(),imageLife:0};records.set(a.id,rec);list.append(node);}
  if(rec.busy||rec.cancelling)return;const changed=!!rec.transportError||JSON.stringify(rec.data)!==JSON.stringify(a);rec.transportError='';rec.data=a;if(changed)render(rec);
 }
 function disposeRecord(rec){
  rec.disposed=true;rec.epoch++;if(rec.popup){rec.popup.close();rec.popup=null;}
  for(const input of rec.node.querySelectorAll('input[type=password]'))input.value='';
  revoke(rec);rec.pendingImages.clear();rec.node.remove();records.delete(rec.data.id);removedIds.add(rec.data.id);
 }
 function reconcile(accounts,epochs){
  if(!Array.isArray(accounts)||accounts.some(a=>!a||typeof a.id!=='string'||!a.id||provider==='vk'&&(!/^[a-f0-9]{32}$/.test(a.id)||a.provider!==undefined&&a.provider!=='vk'))||new Set(accounts.map(a=>a.id)).size!==accounts.length)throw new Error('не удалось прочитать список аккаунтов');
  const present=new Set(accounts.map(a=>a.id));
  for(const [id,rec] of records)if(!present.has(id))disposeRecord(rec);
  for(const a of accounts){const rec=records.get(a.id);if(!rec||!epochs||rec.epoch===epochs.get(a.id))upsert(a);}
 }
 async function emailLogin(rec,service){
  if(!alive()||rec.disposed||rec.busy||rec.cancelling)return;
  const popup=win.open('about:blank','repustar-email-'+rec.data.id,'popup,width=520,height=720');
  if(!popup){rec.error='Разрешите всплывающие окна для входа.';render(rec);return;}
  try{popup.opener=null;}catch(_){}
  rec.popup=popup;await act(rec,'start',{provider:service});
  const target=rec.data.authorization_url;delete rec.data.authorization_url;
  if(!alive()||popup.closed)return;
  try{const u=new win.URL(target);if(u.protocol!=='https:'||u.hostname!=='accounts.google.com'||u.username||u.password||u.port||!['/o/oauth2/auth','/o/oauth2/v2/auth'].includes(u.pathname))throw new Error();popup.location.replace(u.href);}
  catch(_){popup.close();if(!rec.error)rec.error='Не удалось открыть официальный вход. Попробуйте снова.';render(rec);}
 }
 async function showVK(rec){
  if(provider!=='vk'||!alive()||rec.disposed||rec.showing||rec.busy||rec.cancelling||!['checking','qr_ready'].includes(rec.data.phase))return;
  const epoch=rec.epoch,life=lifecycle;rec.showing=true;rec.vkWindowNote='';render(rec);
  try{
   const result=await request(rec.path+'/show-login','POST',{});
   if(alive()&&life===lifecycle&&epoch===rec.epoch)rec.vkWindowNote=result.window==='focused'?'Официальное окно VK открыто.':result.window==='restored'?'Окно VK восстановлено. Если оно позади, выберите его на панели задач.':'Не удалось открыть окно этой попытки. Если окно VK уже открыто, выберите его на панели задач.';
  }catch(e){if(alive()&&life===lifecycle&&epoch===rec.epoch)rec.vkWindowNote='Не удалось показать окно VK. Статус входа не изменён.';}
  finally{rec.showing=false;if(alive()&&life===lifecycle&&!rec.disposed)render(rec);}
 }
 async function act(rec,action,body){
  if(!alive()||rec.disposed||(action!=='cancel'&&(rec.busy||rec.cancelling)))return;
  const epoch=++rec.epoch,life=lifecycle;rec.busy=action!=='cancel';rec.cancelling=action==='cancel';rec.error='';rec.uncertain=true;
  if(action==='cancel'&&rec.popup){rec.popup.close();rec.popup=null;}
  if(action==='start'){rec.vkWindowNote='';rec.data={...rec.data,phase:'starting'};}render(rec);
  try{const result=await request(rec.path+'/'+action,'POST',body);if(!alive()||life!==lifecycle||epoch!==rec.epoch)return;rec.data={...rec.data,...(result.account||result)};rec.uncertain=false;if(action==='label')rec.editing=false;}
  catch(e){if(alive()&&life===lifecycle&&epoch===rec.epoch)rec.error=e.message;}
  finally{if(alive()&&life===lifecycle&&epoch===rec.epoch){rec.busy=false;rec.cancelling=false;render(rec);}}
 }
 async function removeAccount(rec){
  if(!alive()||rec.disposed||rec.cancelling||!win.confirm('Удалить этот аккаунт из панели? Локальная сессия будет перенесена в архив. Удалённый вход не отзывается.'))return;
  const epoch=++rec.epoch,life=lifecycle;rec.cancelling=true;rec.error='';render(rec);
  try{await request(rec.path+'/delete','POST',{confirmed:true});if(!alive()||life!==lifecycle||epoch!==rec.epoch)return;
   const state=await request(base);if(!alive()||life!==lifecycle||epoch!==rec.epoch)return;
   if(!Array.isArray(state.accounts)||state.accounts.some(a=>a.id===rec.data.id))throw new Error('не удалось подтвердить удаление');
   listEpoch++;reconcile(state.accounts);notice.textContent=records.size?'':'нет аккаунтов';
  }catch(e){if(alive()&&life===lifecycle&&epoch===rec.epoch)rec.error=e.message;}
  finally{if(alive()&&life===lifecycle&&epoch===rec.epoch){rec.busy=false;rec.cancelling=false;if(records.has(rec.data.id))render(rec);}}
 }
 async function refresh(){
  if(!alive()||listBusy)return;listBusy=true;const life=lifecycle,listing=++listEpoch;
  const epochs=new Map(Array.from(records,([id,r])=>[id,r.epoch]));
  try{const data=await request(base);if(alive()&&life===lifecycle&&listing===listEpoch){
   reconcile(data.accounts,epochs);
   notice.textContent=records.size?'':'нет аккаунтов';
   await Promise.all(Array.from(records.values(),async rec=>{
    if(rec.disposed||rec.busy||rec.cancelling)return;const epoch=rec.epoch;
    try{const result=await request(rec.path+'/status');if(alive()&&life===lifecycle&&rec.epoch===epoch){upsert({...rec.data,...(result.account||result),id:rec.data.id});if(rec.data.phase==='qr_ready')image(rec,rec.path+'/qr.png','aw-qr','qr для входа',epoch);}}
    catch(e){if(alive()&&life===lifecycle&&rec.epoch===epoch){rec.transportError=e.message;render(rec);}}
   }));
  }}catch(e){if(alive()&&life===lifecycle&&listing===listEpoch){notice.textContent=e.message;for(const rec of records.values()){rec.transportError=e.message;render(rec);}}}
  finally{if(life===lifecycle)listBusy=false;}
 }
 async function create(){
  if(!alive()||add.disabled)return;add.disabled=true;const life=lifecycle;
  try{await request(base,'POST',{});if(alive()&&life===lifecycle)await refresh();}catch(e){if(alive()&&life===lifecycle)notice.textContent=e.message;}finally{if(alive()&&life===lifecycle)add.disabled=false;}
 }
 function suspend(){
  paused=true;lifecycle++;listBusy=false;win.clearInterval(interval);interval=null;
  for(const c of controllers)c.abort();
  for(const rec of records.values()){if(rec.popup){rec.popup.close();rec.popup=null;}rec.epoch++;rec.busy=false;rec.cancelling=false;for(const input of rec.node.querySelectorAll('input[type=password]'))input.value='';revoke(rec);}
 }
 function resume(event){
  if(disposed||!event.persisted)return;paused=false;add.disabled=false;
  for(const rec of records.values())render(rec);
  refresh();win.clearInterval(interval);interval=win.setInterval(refresh,2000);
 }
 const api={destroy(){if(disposed)return;suspend();disposed=true;win.removeEventListener('pagehide',suspend);win.removeEventListener('pageshow',resume);}};
 win.addEventListener('pagehide',suspend);win.addEventListener('pageshow',resume);
 root.__accountWorkspace=api;refresh();interval=win.setInterval(refresh,2000);return api;
}
// The sidebar is a read-only view of the host's existing account-list polling.
const menuActive={starting:'Идёт вход',closing:'Завершаем вход',waiting:'Идёт вход',checking:'Проверяется',verifying:'Проверяется',qr_ready:'Нужен QR',password_required:'Нужен пароль',manual_required:'Подтвердите вход'};
function menuStatus(account){
 const phase=account?.phase||account?.status;
 if(Object.hasOwn(menuActive,phase))return [menuActive[phase],'busy'];
 if(phase==='unavailable'||!phase&&account?.connected!==true)return ['Статус недоступен','unavailable'];
 if(['error','failed','expired'].includes(phase))return [phase==='expired'?'Вход истёк':'Ошибка входа','error'];
 if(account?.stale===true||account?.restored===true||['disconnected','idle'].includes(phase)&&(account.session_saved===true||account.configured===true))return ['Нужна проверка','review'];
 if(['connected','authenticated','authorized'].includes(phase)||!phase&&account?.connected===true)return ['Подключён','connected'];
 if(['disconnected','idle','cancelled'].includes(phase))return ['Не подключён','empty'];
 if(['client_missing','missing_client','not_configured'].includes(phase))return ['Не настроен','unavailable'];
 return ['Статус недоступен','unavailable'];
}
function renderMenu(doc,provider,accounts,value){
 if(!Object.hasOwn(names,provider))return;
 const group=doc.getElementById(provider+'-account-service'),list=group?.querySelector('.aw-menu-accounts'),action=group?.querySelector('.aw-menu-action');
 if(!list||!action)return;
 const records=accounts?.length?accounts: [Array.isArray(accounts)?{phase:'disconnected'}:value];
 const rows=records.map((account,index)=>{
  const phone=typeof account?.phone==='string'?account.phone.match(/\d{4}$/)?.[0]:null;
  const identity=[account?.label,account?.name,account?.email,account?.username,phone?'Тел. •••• '+phone:null].find(item=>typeof item==='string'&&item.trim());
  return {identity:identity?.trim()||(records.length>1?'Аккаунт '+(index+1):''),status:menuStatus(account)};
 });
 const states=new Set(rows.map(row=>row.status[1]));
 const canCheck=provider==='email'&&records.some((account,index)=>['review','error','connected'].includes(rows[index].status[1])&&(
  account?.method==='manual'&&account.session_saved===true&&account.configured===true||
  account?.method==='oauth'&&(account.configured===true||account.phase==='connected')&&Array.isArray(account.oauth_providers)&&account.oauth_providers.some(option=>option.id==='google'&&option.available===true)
 ));
 const verb=states.has('busy')?'Открыть':(states.has('review')||states.has('error'))?(canCheck?'Проверить':'Настроить'):states.has('empty')?'Подключить':canCheck?'Проверить':'Аккаунты';
 const key=JSON.stringify([rows,verb]);if(list.dataset.summary===key)return;list.dataset.summary=key;
 action.textContent=verb;action.setAttribute('aria-label',names[provider]+': '+verb+' — перейти к аккаунтам');
 const span=(cls,text)=>Object.assign(doc.createElement('span'),{className:cls,textContent:text});
 list.replaceChildren(...rows.map(({identity,status:[text,state]})=>{
  const row=doc.createElement('div');row.className='aw-menu-account';row.dataset.state=state;
  if(identity){const label=span('aw-menu-identity',identity);label.title=identity;row.append(label);}
  row.append(span('aw-menu-status',text));return row;
 }));
}

global.StarAccountWorkspace={mount,renderMenu};
})(window);
