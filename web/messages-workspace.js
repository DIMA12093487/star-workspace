/* Stored messages only on navigation. Provider reads require explicit scoped clicks.
 * No send, authentication, polling, inferred peers or fabricated histories. */
(function(global){
 'use strict';
 // Passive /contacts evidence is provider-scoped and retained locally only.
 // Counts are records/threads, not unique messages; acceptance is not delivery.
 // Absence, bindings and imports never establish that nobody wrote.
 const HISTORY_LABELS={outgoing_observed:'Писали',accepted:'Принято',unknown:'Нет подтверждённой истории'};
 function contactHistory(item){
  const h=item?.contact_history;
  const state=h&&Object.prototype.hasOwnProperty.call(HISTORY_LABELS,h.state)?h.state:'unknown';
  return {state,label:HISTORY_LABELS[state],known:item?.contacted===true&&state!=='unknown',
   evidence:Array.isArray(h?.evidence)?h.evidence:[],coverage:h?.coverage||{}};
 }
 function scopeContact(item,account){
  if(!account)return item;
  const h=contactHistory(item),evidence=[];
  for(const e of h.evidence){
   const scoped=e.by_account?.find(a=>a.account_id===account);
   if(scoped)evidence.push({provider:e.provider,endpoint:e.endpoint,...scoped});
   else if(e.account_id===account&&e.outgoing_evidence==='observed'&&e.outgoing)evidence.push(e);
  }
  const state=evidence.some(e=>e.accepted_records)?'accepted':evidence.length?'outgoing_observed':'unknown';
  const known=h.known&&state!=='unknown';
  return {...item,contacted:known?true:null,history_state:state,contact_history:{...item.contact_history,state,contacted:known?true:null,evidence}};
 }
 const CHANNELS={telegram:'Telegram',whatsapp:'WhatsApp',vk:'VK',email:'Почта'};
 const PARSER_SOURCES=new Set(['yandex','google','2gis']);
 function telegramUsername(value){
  if(typeof value!=='string')return '';
  return (/^(?:@|https:\/\/t\.me\/)([A-Za-z][A-Za-z0-9_]{3,31})\/?$/i.exec(value)||[])[1]||'';
 }
 function telegramCompanies(rows){
  const names=new Map();
  for(const row of rows){
   const name=typeof row.facts?.name==='string'?row.facts.name.trim():'';
   if(!PARSER_SOURCES.has(row.source)||!name||telegramUsername(name))continue;
   for(const endpoint of row.channels?.telegram||[]){
    const key=telegramUsername(endpoint).toLowerCase();if(!key)continue;
    if(!names.has(key))names.set(key,new Map());
    const label=name.replace(/\s+/g,' ').toLocaleLowerCase('ru');
    if(!names.get(key).has(label))names.get(key).set(label,name);
   }
  }
  return names;
 }
 function telegramIdentity(item,names){
  const evidence=contactHistory(item).evidence.find(e=>telegramUsername(e.endpoint)&&(e.accepted_records||e.outgoing_threads||e.telegram_history_outgoing_records||e.outgoing));
  const observed=evidence?.telegram_history_evidence?.find(e=>telegramUsername(e.endpoint).toLowerCase()===telegramUsername(evidence.endpoint).toLowerCase());
  const original=item.channels?.telegram?.find(e=>telegramUsername(e).toLowerCase()===telegramUsername(evidence?.endpoint).toLowerCase());
  const username=telegramUsername(observed?.endpoint)||telegramUsername(original)||telegramUsername(evidence?.endpoint);
  const matches=names.get(username.toLowerCase());
  return {label:username?'@'+username:'Без юзернейма',company:matches?.size===1?matches.values().next().value:'Неизвестно'};
 }
 function mount(doc,options={}){
  const root=options.root,win=doc.defaultView,history=options.historyAPI||win.SimpleParser;
  if(!root)throw new Error('Messages root required');
  let disposed=false,channel='telegram',items=[],accounts=[],selected=null,detail=null,activeThread='',generation=0,listGeneration=0,busy=false,searchTimer,tgNames=new Map();
  const drafts=new Map(),controllers=new Set(),accountFilters=new Map(),activeAccount=()=>accountFilters.get(channel)||'';
  const el=(tag,text,cls)=>{const n=doc.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n;};
  const button=(text,fn,cls)=>{const n=el('button',text,cls);n.type='button';n.addEventListener('click',fn);return n;};
  const field=(parent,label,name,kind='input')=>{const wrap=el('label',label),n=el(kind);n.name=name;wrap.append(n);parent.append(wrap);return n;};
  const option=(target,value,label)=>{const n=el('option',label);n.value=value;target.append(n);return n;};
  const leadPath=id=>'/api/lead-workspace/leads/'+encodeURIComponent(id);
  async function request(path,method='GET',body){
   const c=new win.AbortController();controllers.add(c);const timer=win.setTimeout(()=>c.abort(),method==='GET'?15000:60000);
   try{const r=await win.fetch(path,{method,signal:c.signal,cache:'no-store',headers:{'Content-Type':'application/json','X-Repustar-Request':'1'},...(body===undefined?{}:{body:JSON.stringify(body)})});
    const data=await r.json();if(!r.ok&&path.endsWith('/suggest'))throw new Error(data.error||'Советчик недоступен.');if(!r.ok)throw new Error(r.status===404?'Раздел сообщений ещё не подключён на сервере.':r.status===409?'Карточка изменилась; обновите сохранённые данные.':r.status===503?'Адаптер недоступен. Сохранённая история не изменена.':'Не удалось выполнить запрос ('+r.status+').');return data;
   }finally{win.clearTimeout(timer);controllers.delete(c);}
  }
  function link(parent,label,value){if(typeof value!=='string'||!value)return;let url;try{url=new URL(value);}catch{return;}if(!['http:','https:'].includes(url.protocol)||url.username||url.password)return;const a=el('a',label);a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';parent.append(a);}
  root.classList.add('messages-workspace');
  const heading=el('header',undefined,'workspace-heading');heading.append(el('h1','Сообщения'),el('span','Сохранённая история','messages-mode'));root.append(heading);
  const tabs=el('nav',undefined,'messages-tabs');tabs.setAttribute('aria-label','Канал сообщений');root.append(tabs);
  const notice=el('p','','lw-notice messages-notice');notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');root.append(notice);
  const layout=el('div',undefined,'messages-layout'),left=el('section',undefined,'panel messages-contacts'),conversation=el('section',undefined,'panel messages-conversation');layout.append(left,conversation);root.append(layout);
  const listTop=el('div',undefined,'messages-list-top');left.append(listTop);
  const listTitle=el('div',undefined,'messages-list-title'),count=el('span','','messages-count');
  listTitle.append(el('h2','Диалоги'),count);listTop.append(listTitle);
  const accountFilter=field(listTop,'Аккаунт для просмотра','dialog-account','select');
  accountFilter.parentElement.className='messages-account-filter';
  function renderAccountFilter(){
   accountFilter.replaceChildren();option(accountFilter,'','Все аккаунты');
   const choices=accounts.filter(a=>a.provider===channel);
   for(const a of choices)option(accountFilter,a.id,a.label);
   accountFilter.value=activeAccount();accountFilter.disabled=!choices.length;
  }
  renderAccountFilter();
  accountFilter.addEventListener('change',()=>{accountFilters.set(channel,accountFilter.value);win.clearTimeout(searchTimer);clearSelection();items=[];list.replaceChildren();reload();});
  const statusLabels=win.RepustarLeads?.statusLabels||{},rank=['interested','replied','new','paid','declined'];
  const statusFilter=field(listTop,'Статус лида','dialog-status-filter','select');
  option(statusFilter,'','Все статусы');for(const [key,label] of Object.entries(statusLabels))option(statusFilter,key,label);
  const sort=field(listTop,'Сортировка','dialog-sort','select');
  option(sort,'status','Сначала заинтересованные');option(sort,'recent','Сначала недавние');
  for(const control of [statusFilter,sort])control.addEventListener('change',()=>{renderList();});
  const search=el('input');search.name='search';search.type='search';search.placeholder='Поиск по диалогам';search.setAttribute('aria-label','Поиск по диалогам');listTop.append(search);
  const list=el('div',undefined,'messages-list');list.setAttribute('aria-label','Диалоги с исходящими');left.append(list);
  const tools=el('details',undefined,'messages-tools');tools.append(el('summary','Управление контактами'));
  tools.append(button('Обновить список',()=>reload()));left.append(tools);
  const historyImport=el('details',undefined,'messages-manual');historyImport.append(el('summary','Загрузить контакты из истории Telegram'));
  const historyAccount=field(historyImport,'Аккаунт Telegram','history-account','select');option(historyAccount,'','Выберите аккаунт');
  historyImport.append(el('p','До 100 диалогов за проход. Исходящие проверяются максимум у 25 пользователей. Без отправок и отметок о прочтении; охват неполный.','lw-muted'));
  const historyLoad=button('Загрузить историю выбранного аккаунта',async()=>{
   if(busy||!historyAccount.value)return;
   if(!win.confirm('Загрузить пользователей из истории выбранного Telegram-аккаунта и проверить исходящие? Будут сохранены только контакты и признаки исходящих, без текстов сообщений.'))return;
   busy=true;historyLoad.disabled=true;notice.textContent='Загружаем историю выбранного Telegram-аккаунта…';
   try{const data=await request('/api/messages/history/import','POST',{account_id:historyAccount.value,approved:true,scope:'telegram_personal_history_metadata_and_outgoing',limit:100});if(disposed)return;notice.textContent='История загружена. Сохранено контактов по аккаунтам: '+data.total+'. Охват неполный; сообщения не отправлялись.';clearSelection();await reload();}
   catch(e){if(!disposed)notice.textContent=e.message;}finally{busy=false;historyLoad.disabled=false;}
  });historyImport.append(historyLoad);tools.append(historyImport);
  const manual=el('details',undefined,'messages-manual');manual.append(el('summary','Добавить контакт вручную'));
  const form=el('form');const name=field(form,'Название / имя','name'),manualProvider=field(form,'Канал','provider','select'),endpoint=field(form,'Контакт (точное значение)','endpoint'),notes=field(form,'Заметка','notes','textarea');
  name.required=true;name.maxLength=200;endpoint.required=true;endpoint.maxLength=1000;notes.maxLength=5000;
  for(const [key,label]of Object.entries(CHANNELS))option(manualProvider,key,label);
  const guidance=el('p','Контакт сохраняется локально. В списке диалогов он появится, только если есть подтверждённое исходящее.','lw-muted');
  const save=el('button','Сохранить контакт');save.type='submit';form.append(guidance,save);manual.append(form);tools.append(manual);
  form.addEventListener('submit',async event=>{event.preventDefault();if(save.disabled||!form.reportValidity())return;save.disabled=true;
   const payload={name:name.value.trim(),channels:{[manualProvider.value]:[endpoint.value.trim()]},notes:notes.value};
   try{await request('/api/messages/contacts','POST',payload);if(disposed)return;name.value='';endpoint.value='';notes.value='';notice.textContent='Контакт сохранён локально. Синхронизация и отправка не выполнялись.';await reload();}
   catch(e){if(!disposed)notice.textContent=e.message;}finally{save.disabled=false;}
  });
  const dateText=(value,opts)=>{const d=new Date(value||'');return Number.isFinite(d.getTime())?d.toLocaleString('ru-RU',opts):'';};
  const lastOutgoing=item=>contactHistory(item).evidence.map(e=>Date.parse(e.last_outgoing||e.outgoing?.date||'')).filter(Number.isFinite).reduce((a,b)=>Math.max(a,b),-Infinity);
  const title=item=>channel==='telegram'?telegramIdentity(item,tgNames).label:item.facts?.name||'Контакт';
  const companyLine=item=>'Компания: '+telegramIdentity(item,tgNames).company;
  const chatEndpoint=item=>contactHistory(item).evidence.find(e=>e.endpoint&&(e.accepted_records||e.outgoing_threads||e.telegram_history_outgoing_records||e.outgoing))?.endpoint||item.channels?.[channel]?.[0]||'';
  function avatar(item){const name=title(item).trim().replace(/^@/,'');const parts=name.split(/\s+/);const letters=parts.length>1?parts.map(p=>Array.from(p)[0]).slice(0,2).join(''):Array.from(name).slice(0,2).join('');const n=el('span',letters.toLocaleUpperCase()||'·','messages-avatar');n.setAttribute('aria-hidden','true');return n;}
  function placeholder(parent,label,text){const box=el('div',undefined,'messages-empty');box.append(el('strong',label),el('p',text));parent.append(box);}
  function empty(){conversation.replaceChildren();placeholder(conversation,'Выберите диалог','Здесь откроется сохранённая переписка.');}
  function clearSelection(){++generation;selected=null;detail=null;activeThread='';layout.classList.remove('has-dialog');empty();}
  function chatHeader(){const head=el('header',undefined,'messages-chat-head'),back=button('‹',()=>{const id=selected?.id;clearSelection();renderList();Array.from(list.children).find(n=>n.dataset.id===id)?.focus();},'messages-back');back.setAttribute('aria-label','Назад к диалогам');
   const identity=el('div',undefined,'messages-identity');const address=chatEndpoint(selected),name=el('h2',title(selected));name.tabIndex=-1;const label=accounts.find(a=>a.id===activeAccount()&&a.provider===channel)?.label;const subtitle=(channel==='telegram'?companyLine(selected):CHANNELS[channel]+(address&&address!==title(selected)?' · '+address:''))+(label?' · '+label:'');const caption=el('p',subtitle);caption.title=subtitle;identity.append(name,caption);head.append(back,avatar(selected),identity,el('span','Только просмотр','messages-mode'));conversation.append(head);}
  async function reload(){
   const token=++listGeneration,needle=search.value.trim().toLocaleLowerCase('ru'),q=new URLSearchParams({provider:channel});if(channel!=='telegram')q.set('q',search.value);count.textContent='…';
   try{const data=await request('/api/messages/contacts?'+q);if(disposed||token!==listGeneration)return;
    const rows=Array.isArray(data.items)?data.items:[];
    if(channel==='telegram')tgNames=telegramCompanies(rows);
    items=rows.map(item=>scopeContact(item,activeAccount())).filter(item=>contactHistory(item).known&&(channel!=='telegram'||!needle||[title(item),telegramIdentity(item,tgNames).company,item.user_id,item.facts?.name,item.facts?.contact_name,item.facts?.city,item.facts?.address,chatEndpoint(item),...(!activeAccount()?item.channels?.telegram||[]:[])].some(v=>String(v??'').toLocaleLowerCase('ru').includes(needle)))).sort((a,b)=>(lastOutgoing(b)-lastOutgoing(a))||title(a).localeCompare(title(b),'ru'));
    if(selected){const fresh=items.find(item=>item.id===selected.id||(selected.lead_id&&item.lead_id===selected.lead_id));if(fresh)selected=fresh;else clearSelection();}renderList();}
   catch(e){if(!disposed&&token===listGeneration){list.replaceChildren();count.textContent='Список недоступен';notice.textContent=e.message;}}
  }
  function renderList(){
   const visible=items.filter(item=>channel!=='telegram'||!statusFilter.value||(item.status||'new')===statusFilter.value);
   const priority=item=>{const n=rank.indexOf(item.status||'new');return n<0?rank.length:n;};
   if(channel==='telegram'&&sort.value==='status')visible.sort((a,b)=>priority(a)-priority(b));
   if(selected&&!visible.some(item=>item.id===selected.id))clearSelection();
   count.textContent=String(visible.length);list.replaceChildren();
   if(!visible.length&&items.length){placeholder(list,'Нет диалогов с этим статусом','Выберите другой статус.');return;}
   if(!items.length)placeholder(list,search.value.trim()?'Ничего не найдено':'Нет диалогов с исходящими',search.value.trim()?'Попробуйте другое имя или адрес.':activeAccount()?'Для этого аккаунта нет сохранённых подтверждений исходящих. История может быть неполной.':'Здесь появятся только контакты, которым уже писали по доступной истории.');
   for(const item of visible){const h=contactHistory(item),b=button('',()=>open(item,true),'messages-contact');b.dataset.id=item.id;b.setAttribute('aria-pressed',String(selected?.id===item.id));
    const text=el('span',undefined,'messages-row-text'),row=el('span',undefined,'messages-row-title'),stamp=lastOutgoing(item);row.append(el('strong',title(item)));if(Number.isFinite(stamp))row.append(el('small',dateText(stamp,{day:'numeric',month:'short'})));
    const address=chatEndpoint(item),subtitle=channel==='telegram'?companyLine(item):(h.state==='accepted'?'Принято провайдером':'Есть исходящее')+(address&&address!==title(item)?' · '+address:'');const caption=el('small',subtitle,'messages-row-subtitle');caption.title=subtitle;text.append(row,caption);if(channel==='telegram')text.append(el('small',statusLabels[item.status||'new']||'Новый','dialog-status'));b.append(avatar(item),text);list.append(b);}
  }
  async function open(item,focus=false){
   if(!contactHistory(item).known)return;
   const token=++generation;selected=item;detail=null;activeThread='';layout.classList.add('has-dialog');for(const b of list.children)b.setAttribute('aria-pressed',String(b.dataset.id===item.id));
   conversation.replaceChildren();chatHeader();placeholder(conversation,'Загрузка…','Открываем сохранённую карточку.');
   if(focus){const h=conversation.querySelector('h2');h.tabIndex=-1;h.focus({preventScroll:true});}
   if(item.history_only||!item.lead_id){renderConversation(token);return;}
   try{const data=await request(leadPath(item.lead_id));if(disposed||token!==generation)return;detail=data;renderConversation(token);}
   catch(e){if(!disposed&&token===generation){notice.textContent=e.message;renderConversation(token);}}
  }
  function renderFacts(parent){
   const f=selected.facts||detail?.facts||{},facts=el('section',undefined,'messages-facts');facts.append(el('h3','Факты и подсказки для обращения'));
   for(const [label,value]of [['Компания',f.name],['Город',f.city],['Адрес',f.address],['Рейтинг',f.rating],['Отзывы',f.reviews],['Контактное лицо',f.contact_name]])if(value!==undefined&&value!==null&&value!=='')facts.append(el('p',label+': '+value));
   const links=el('div',undefined,'company-links');link(links,'Сайт',f.site||f.website);link(links,'Карточка источника',f.maps_url);facts.append(links);
   facts.append(el('p','Филиалы: '+(history?.branchCountLabel?history.branchCountLabel(f):'неизвестно')));
   const source=selected.source||detail?.provider,occurrences=detail?.occurrences||[],matching=occurrences.find(o=>o.job_id===selected.job_id);
   // Never replace the saved full conditions by a query/city-only projection.
   const settings=selected.settings||selected.occurrences?.find(o=>o.job_id===selected.job_id)?.settings||matching?.settings;
   facts.append(el('p','Источник: '+({yandex:'Яндекс Карты',google:'Google Карты','2gis':'2ГИС',manual:'Ручной контакт'}[source]||source||'неизвестно')+(selected.job_id?' · Поиск '+selected.job_id:''),'lw-muted'));
   const hints=el('div',undefined,'messages-hints');hints.append(el('p','Подсказки по сохранённым фактам, не ИИ-анализ. Перед обращением проверьте актуальность данных.'));
   if(f.rating!==undefined&&f.rating!==null)hints.append(el('p','Обсудите рейтинг '+f.rating+' и отзывы без обещаний результата.'));
   if(!f.site&&!f.website)hints.append(el('p','Сайт не сохранён — уточните официальный адрес, не утверждайте, что сайта нет.'));
   if(detail?.notes)hints.append(el('p','Заметки: '+detail.notes));facts.append(hints);
   const problems=el('section',undefined,'messages-problems');problems.append(el('h3','Все проблемные точки'));
   if(source==='manual')problems.append(el('p','У ручного контакта нет подтверждённых данных парсера.'));
   else if(!settings)problems.append(el('p','Полные условия выбранного поиска недоступны. Проблемные точки не вычисляются по подставленным порогам.'));
   else{
    const points=history?.problemPoints?history.problemPoints(f,settings):null;
    if(points===null)problems.append(el('p','Помощник проверки точек недоступен.'));
    else if(!points.length)problems.append(el('p','В сохранённых фактах нет подтверждённых проблемных точек по условиям этого поиска. Это не доказательство отсутствия проблем.'));
    else{const ul=el('ul',undefined,'problem-list');for(const point of points){const li=el('li');li.append(el('strong',point.name||f.name||'Точка'),el('p',point.address||'Адрес не сохранён'),el('p','Рейтинг: '+(point.rating??'неизвестно')+' · Отзывы: '+(point.reviews??'неизвестно')));link(li,'Источник',point.source_url||point.maps_url);if(point.checked_at)li.append(el('small','Проверено: '+point.checked_at));ul.append(li);}problems.append(ul);}
   }
   // Facts/problems stay in normal flow, including narrow screens; no hidden inspector.
   parent.append(facts,problems);
  }
  function renderConversation(token){
   const preserveFocus=conversation.querySelector('h2')===doc.activeElement;
   conversation.replaceChildren();chatHeader();if(preserveFocus)conversation.querySelector('h2').focus({preventScroll:true});
   const content=el('div',undefined,'messages-chat-content'),body=el('section',undefined,'messages-dialog');conversation.append(content);content.append(body);
   const info=el('aside',undefined,'messages-chat-info');content.append(info);
   const evidenceDetails=el('details',undefined,'messages-evidence-toggle');evidenceDetails.append(el('summary','Сведения об исходящих'));info.append(evidenceDetails);
   // Use list metadata scoped to this channel; detail may span other providers.
   const h=contactHistory(selected),summary=el('section',undefined,'messages-history-summary');
   summary.append(el('h3','История обращений · '+CHANNELS[channel]),el('span',h.label,'messages-history-badge messages-history-'+h.state));
   for(const e of h.evidence){
    const evidence=el('article',undefined,'messages-history-evidence');
    evidence.append(el('strong',e.endpoint||'Telegram · без юзернейма'));
    for(const [key,label]of [['accepted_records','Принято провайдером (записей)'],['outgoing_threads','Диалогов с сохранёнными исходящими'],['unknown_records','Неопределённый результат (записей)'],['failed_records','Неудачных попыток (записей)'],['pending_records','Ожидающие / другие состояния (записей)']]){
     if(Number.isSafeInteger(e[key])&&e[key]>=0)evidence.append(el('p',label+': '+e[key]));
    }
    const outgoingAt=dateText(e.last_outgoing||e.outgoing?.date,{year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
    if(outgoingAt)evidence.append(el('small','Исходящее: '+outgoingAt));
    summary.append(evidence);
   }
   const scans={bounded_scan_complete:'ограниченная локальная выборка просмотрена',truncated:'выборка ограничена',unavailable:'недоступно',not_configured:'не подключено'};
   summary.append(el('p','Охват: только локально сохранённые данные, не полная история провайдера. Диалоги: '+(scans[h.coverage.threads]||'неизвестно')+'; рассылки: '+(scans[h.coverage.mailings]||'неизвестно')+'.','lw-muted'));
   summary.append(el('p',h.known?'Есть сохранённое подтверждение обращения. «Принято» означает принятие провайдером, не подтверждение доставки. Счётчики отражают записи и диалоги, могут пересекаться и не равны числу уникальных сообщений.':'Сохранённых данных недостаточно для подтверждения обращения. Это не означает, что контакту не писали.','lw-muted'));
   evidenceDetails.append(summary);
   if(channel==='telegram'){
    const item=selected,current=detail?.status||item.status||'new',choice=field(info,'Статус лида','dialog-status','select');
    for(const key of rank)option(choice,key,statusLabels[key]);
    if(!rank.includes(current))option(choice,current,statusLabels[current]||current);
    choice.value=current;
    choice.addEventListener('change',async()=>{
     choice.disabled=true;
     try{
      const saved=item.lead_id?await request(leadPath(item.lead_id),'PATCH',{revision:detail?.revision||item.revision,changes:{status:choice.value}}):
       await request('/api/messages/dialog-status','POST',{id:item.id,status:choice.value});
      if(disposed||token!==generation)return;
      Object.assign(item,{status:saved.status,revision:saved.revision,lead_id:saved.id});
      if(detail)Object.assign(detail,{status:saved.status,revision:saved.revision});
      notice.textContent='Статус сохранён.';await reload();
      if(selected&&token===generation){const fresh=items.find(r=>r.lead_id===saved.id);if(fresh)await open(fresh);}
     }catch(e){if(token===generation){choice.value=item.status||current;notice.textContent=e.message;}}
     finally{choice.disabled=false;}
    });
   }
   if(selected.history_only){
    placeholder(body,h.state==='accepted'?'Отправка принята провайдером':'Исходящее подтверждено','Текст переписки не загружен. Сохранены только сведения об исходящем.');
    return;
   }
   renderFacts(info);
   if(!detail||selected.needs_import){
    placeholder(body,'Текст переписки не сохранён','Есть сведения об исходящем. Чтобы привязать переписку, добавьте эту карточку из истории поиска.');
    if(selected.job_id&&selected.key){const importButton=button('Добавить выбранную компанию в локальные контакты',async()=>{
     if(busy)return;busy=true;importButton.disabled=true;const item=selected;
     try{const data=await request('/api/messages/import','POST',{job_id:item.job_id,key:item.key});if(disposed||token!==generation)return;const id=data.lead_id||data.id;if(!id)throw new Error('Сервер не вернул идентификатор карточки.');item.lead_id=id;item.needs_import=false;await open(item);}
     catch(e){if(!disposed&&token===generation)notice.textContent=e.message;}finally{busy=false;importButton.disabled=false;}
    });body.append(importButton);}
    return;
   }
   const data=detail,threads=(data.threads||[]).filter(t=>t.provider===channel&&(!activeAccount()||t.account_id===activeAccount()));
   const settingsPanel=el('details',undefined,'messages-chat-settings');settingsPanel.append(el('summary','Подключение и синхронизация'));info.prepend(settingsPanel);
   const threadChoice=field(settingsPanel,'Сохранённый диалог','thread','select');option(threadChoice,'','Выберите сохранённую переписку');
   for(const t of threads)option(threadChoice,t.id,(accounts.find(a=>a.id===t.account_id&&a.provider===channel)?.label||t.account_id)+' · '+t.endpoint);
   if(threads.some(t=>t.id===activeThread))threadChoice.value=activeThread;else if(threads.length){activeThread=threads[0].id;threadChoice.value=activeThread;}
   const binding=el('fieldset',undefined,'lw-binding');binding.append(el('legend','Привязать точный контакт'));
   const accountChoice=field(binding,'Аккаунт','account','select'),endpointChoice=field(binding,'Контакт','endpoint','select');option(accountChoice,'','Выберите аккаунт');option(endpointChoice,'','Выберите контакт');
   for(const a of accounts.filter(a=>a.provider===channel&&(!activeAccount()||a.id===activeAccount())))option(accountChoice,a.id,a.label+(a.read_available?'':' · чтение недоступно'));
   if(activeAccount())accountChoice.value=activeAccount();
   const endpoints=[...(data.channels?.[channel]||[]),...(channel==='vk'?(data.channels?.vk_community||[]):[])];
   for(const value of [...new Set(endpoints)])option(endpointChoice,value,value);
   const approval=el('label','Разрешаю проверку только выбранного контакта этим аккаунтом'),check=el('input');check.type='checkbox';approval.prepend(check);binding.append(approval);
   const bindButton=button('Подтвердить привязку (обращение к провайдеру)',async()=>{
    if(bindButton.disabled||busy)return;const payload={provider:channel,account_id:accountChoice.value,endpoint:endpointChoice.value,approved:true};busy=true;update();
    try{const result=await request(leadPath(data.id)+'/bind','POST',payload);const fresh=await request(leadPath(data.id));if(disposed||token!==generation)return;busy=false;detail=fresh;activeThread=result.thread_id;notice.textContent='Привязка сохранена. Для чтения нажмите «Синхронизировать». Отправки нет.';renderConversation(token);}
    catch(e){if(!disposed&&token===generation)notice.textContent=e.message;}finally{busy=false;if(!disposed&&token===generation)update();}
   });binding.append(bindButton);settingsPanel.append(binding);
   const adapter=el('p','','lw-muted');settingsPanel.append(adapter);
   const sync=button('Синхронизировать только выбранный диалог',async()=>{
    if(sync.disabled||busy)return;const id=threadChoice.value;if(!win.confirm('Прочитать только выбранный диалог '+CHANNELS[channel]+'? Отправки не будет.'))return;
    busy=true;update();try{const fresh=await request(leadPath(data.id)+'/sync','POST',{thread_id:id});if(disposed||token!==generation||threadChoice.value!==id)return;busy=false;detail=fresh;activeThread=id;notice.textContent='Получены сохранённые данные выбранного диалога.';renderConversation(token);}
    catch(e){if(!disposed&&token===generation)notice.textContent=e.message;}finally{busy=false;if(!disposed&&token===generation)update();}
   });settingsPanel.append(sync);
   const timeline=el('div',undefined,'lw-timeline');body.append(timeline);
   function update(){
    const account=accounts.find(a=>a.provider===channel&&a.id===accountChoice.value),thread=threads.find(t=>t.id===threadChoice.value),threadAccount=accounts.find(a=>a.provider===channel&&a.id===thread?.account_id);
    bindButton.disabled=busy||!data.bind_available||account?.read_available!==true||!endpointChoice.value||!check.checked;
    sync.disabled=busy||!thread||!data.sync_available||threadAccount?.read_available!==true;
    adapter.textContent=accounts.some(a=>a.provider===channel&&a.read_available===true)?'Чтение доступно только по явному действию и точной привязке. Отправка отключена.':'Адаптер чтения '+CHANNELS[channel]+' недоступен. Подключение аккаунта само по себе не включает сообщения.';
    if(channel==='vk')adapter.textContent+=' Чтение и отправка ЛС от личного аккаунта пока не реализованы; вход сохранён отдельно.';
    if(channel==='email')adapter.textContent+=' История может быть частичной: проверяйте охват и папки, не считайте INBOX полной цепочкой.';
   }
   const composer=el('section',undefined,'dialog-composer');if(channel==='telegram')body.append(composer);
   function renderComposer(thread){
    composer.replaceChildren();if(channel!=='telegram'||!thread)return;
    const input=field(composer,'Черновик ответа','reply-draft','textarea');
    input.value=drafts.get(thread.id)||'';input.addEventListener('input',()=>drafts.set(thread.id,input.value));
    const result=el('div',undefined,'dialog-suggestion'),feedback=el('p','','lw-muted');
    feedback.setAttribute('role','status');let variant=0;
    const propose=button('Предложить следующее сообщение',()=>generate(0));
    propose.disabled=!thread.messages?.some(m=>m.text?.trim()&&!m.deleted&&!m.failed);
    if(propose.disabled)feedback.textContent='Для подсказки нужен сохранённый текст диалога.';
    composer.append(propose,feedback,result);
    async function generate(n){
     propose.disabled=true;for(const b of result.querySelectorAll('button'))b.disabled=true;
     feedback.textContent='Готовим вариант…';
     try{
      const answer=await request('/api/messages/contacts/'+encodeURIComponent(data.id)+'/suggest','POST',{thread_id:thread.id,variant:n});
      if(disposed||token!==generation||threadChoice.value!==thread.id||!result.isConnected)return;
      variant=n;result.replaceChildren(el('strong',answer.topic),el('p',answer.text));
      result.append(button('Вставить',()=>{input.setRangeText(answer.text,input.selectionStart,input.selectionEnd,'end');drafts.set(thread.id,input.value);input.focus();}),
       button('Ещё вариант',()=>generate(variant+1)));
      feedback.textContent=answer.cached?'Из сохранённых подсказок.':'Вариант готов.';
     }catch(e){if(result.isConnected)feedback.textContent=e.message;}
     finally{propose.disabled=false;for(const b of result.querySelectorAll('button'))b.disabled=false;}
    }
   }
   function renderTimeline(){
    timeline.replaceChildren();const t=threads.find(v=>v.id===threadChoice.value);renderComposer(t);if(!t){placeholder(timeline,'Переписка не привязана','Выбрать аккаунт и привязать контакт можно в настройках диалога.');update();return;}
    const c=t.coverage||{},reply=t.reply||{};
    timeline.append(el('p',reply.stale||c.error?'История может быть устаревшей':c.history_complete===true?'Сохранённая история':'Сохранённая история · охват неполный','messages-chat-note'));
    if(!(t.messages||[]).length)placeholder(timeline,'Текст переписки не сохранён','Это не означает, что переписки не было.');
    let previousDay='';
    for(const m of t.messages||[]){const day=dateText(m.timestamp,{year:'numeric',month:'long',day:'numeric'});if(day&&day!==previousDay){timeline.append(el('p',day,'messages-day'));previousDay=day;}
     const outgoing=m.direction==='outgoing',n=el('article',undefined,'lw-message '+(outgoing?'lw-outgoing':''));n.setAttribute('aria-label',outgoing?'Исходящее':'Входящее');n.append(el('p',m.deleted?'Сообщение удалено':m.text||'Сообщение без текста'),el('small',[m.edited?'Изменено':'',m.failed?'Не доставлено':'',dateText(m.timestamp,{hour:'2-digit',minute:'2-digit'})].filter(Boolean).join(' · ')));timeline.append(n);}
    update();timeline.scrollTop=timeline.scrollHeight;
   }
   threadChoice.addEventListener('change',()=>{activeThread=threadChoice.value;renderTimeline();});for(const n of [accountChoice,endpointChoice,check])n.addEventListener('change',update);renderTimeline();
  }
  for(const [key,label]of Object.entries(CHANNELS)){const b=button(label,()=>{if(channel===key)return;channel=key;for(const c of [statusFilter,sort])c.parentElement.hidden=key!=='telegram';manualProvider.value=key;historyImport.hidden=key!=='telegram';renderAccountFilter();clearSelection();items=[];list.replaceChildren();for(const n of tabs.children)n.setAttribute('aria-pressed',String(n.dataset.provider===key));notice.textContent='';reload();});b.dataset.provider=key;b.setAttribute('aria-pressed',String(key===channel));tabs.append(b);}
  search.addEventListener('input',()=>{win.clearTimeout(searchTimer);searchTimer=win.setTimeout(()=>{clearSelection();reload();},250);});
  function destroy(){disposed=true;++generation;++listGeneration;win.clearTimeout(searchTimer);for(const c of controllers)c.abort();}
  win.addEventListener('pagehide',destroy,{once:true});empty();
  request('/api/messages/accounts').then(data=>{if(disposed)return;accounts=Array.isArray(data.items)?data.items:[];renderAccountFilter();for(const a of accounts.filter(a=>a.provider==='telegram'))option(historyAccount,a.id,a.label);if(selected&&(detail||selected.history_only))renderConversation(generation);}).catch(()=>{if(!disposed)notice.textContent='Список аккаунтов недоступен; чтение провайдеров отключено.';});reload();
  return {reload,destroy};
 }
 const api={mount};global.RepustarMessages=api;if(typeof module!=='undefined'&&module.exports)module.exports={...api,telegramCompanies,telegramIdentity};
})(typeof window!=='undefined'?window:globalThis);
