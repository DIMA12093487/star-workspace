(function(root){
 'use strict';
 const views={today:'Сегодня',customers:'Клиенты',search:'Поиск клиентов',funnel:'Воронка',tasks:'Задачи',analytics:'Аналитика',documents:'Документы',access:'Доступ'};
 function parseMoney(value){
  const text=String(value).trim();if(!text)return null;
  if(!/^\d+(?:[.,]\d{1,2})?$/.test(text))throw new Error('Сумма: рубли и не более двух знаков копеек, без минуса');
  const [rub,frac='']=text.split(/[.,]/);const n=BigInt(rub)*100n+BigInt(frac.padEnd(2,'0'));
  if(n>BigInt(Number.MAX_SAFE_INTEGER))throw new Error('Слишком большая сумма');return Number(n);
 }
 function formatMoney(value){if(!Number.isSafeInteger(value)||value<0)return 'Сумма не указана';const n=BigInt(value);return String(n/100n).replace(/\B(?=(\d{3})+(?!\d))/g,' ')+','+String(n%100n).padStart(2,'0')+' ₽';}
 function safeDownload(value){return typeof value==='string'&&/^\/api\/crm\/documents\/[a-f0-9]+\/download$/.test(value)?value:null;}
 function inviteToken(url){const u=new URL(url);return new URLSearchParams(u.hash.slice(1)).get('invite')||u.searchParams.get('invite')||'';}
 function createController({fetch=root.fetch.bind(root),changed=()=>{},committed=()=>{}}={}){
  const state={session:null,workspace:null,view:'today',error:'',notice:'',busy:false,documents:null,config:null,selected:null};
  function emit(){changed(state);}
  async function request(path,body){
   const options={credentials:'same-origin'};
   if(body!==undefined)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Repustar-Request':'1'},body:JSON.stringify(body)});
   const r=await fetch('/api/crm/'+path,options);const data=await r.json();
   if(!r.ok){const e=new Error(data.error||'Не удалось выполнить запрос');e.status=r.status;e.data=data;throw e;}return data;
  }
  async function load(){try{state.session=await request('session');if(state.session.actor)state.workspace=await request('workspace');}catch(e){state.error=e.message;}emit();}
  function navigate(view){if(!views[view])throw new Error('Неизвестный раздел');state.view=view;state.error='';emit();}
  function fail(e){state.error=e.status===409?'Конфликт версий: запись изменена. Обновите данные и повторите с новой версией. Ввод сохранён.':e.status===403?'Недостаточно прав для этого действия.':e.message;if(e.data?.missing_fields)state.error+=' Не заполнено: '+e.data.missing_fields.join(', ');if(e.status===401){state.session={actor:null,auth_mode:'login_required',setup_required:false};state.workspace=null;}emit();}
  async function mutate(path,body,{refresh=true}={}){
   if(state.busy)return false;state.error='';state.notice='';state.busy=true;emit();
   try{const result=await request(path,body);committed(path,body,result);if(refresh)state.workspace=await request('workspace');state.notice='Сохранено';return true;}catch(e){fail(e);return false;}finally{state.busy=false;emit();}
  }
  function customerCreate(body){if(!body.name?.trim()){fail(new Error('Укажите название клиента'));return Promise.resolve(false);}return mutate('customers/create',body);}
  const customerUpdate=body=>mutate('customers/update',body);
  const sourceSync=()=>mutate('source-sync',{});
  const methods={customerCreate,customerUpdate,sourceSync};
  for(const [name,path] of Object.entries({dealCreate:'deals/create',dealUpdate:'deals/update',dealMove:'deals/move',taskCreate:'tasks/create',taskUpdate:'tasks/update',paymentRecord:'payments/record',expenseRecord:'expenses/record'}))methods[name]=body=>mutate(path,body);
  async function refresh(){try{state.workspace=await request('workspace');state.error='';emit();return true;}catch(e){fail(e);return false;}}
  async function loadDocuments(){try{const [config,list]=await Promise.all([request('documents/config'),request('documents')]);state.config=config;state.documents=list.documents;const id=state.customerRequisites?.deal_id||state.workspace?.deals?.[0]?.id;if(id)state.customerRequisites=await request('documents/customer-requisites/'+encodeURIComponent(id));emit();return true;}catch(e){fail(e);return false;}}
  async function saveIssuer(body){const ok=await mutate('documents/issuer',body,{refresh:false});if(ok)await loadDocuments();return ok;}
  async function loadCustomerRequisites(id){if(state.busy)return false;state.busy=true;emit();try{state.customerRequisites=await request('documents/customer-requisites/'+encodeURIComponent(id));return true;}catch(e){fail(e);return false;}finally{state.busy=false;emit();}}
  async function saveCustomerRequisites(body){const ok=await mutate('documents/customer-requisites',body,{refresh:false});if(ok)await loadDocuments();return ok;}
  async function generateDocument(body){const ok=await mutate('documents/generate',body);if(ok)await loadDocuments();return ok;}
  async function authenticate(kind,body){if(!['setup','login','accept-invite'].includes(kind))throw new Error('Неверный вход');const ok=await mutate('auth/'+kind,body,{refresh:false});if(ok)await load();return ok;}
  async function logout(){const ok=await mutate('auth/logout',{}, {refresh:false});if(ok){state.workspace=null;state.documents=null;state.config=null;state.invitation=null;state.session={actor:null,auth_mode:'login_required',setup_required:false};emit();}return ok;}
  async function invite(body){if(state.busy)return false;state.busy=true;state.error='';emit();try{state.invitation=await request('users/invite',body);emit();return true;}catch(e){fail(e);return false;}finally{state.busy=false;emit();}}
  return {state,load,navigate,request,refresh,loadDocuments,saveIssuer,saveCustomerRequisites,loadCustomerRequisites,generateDocument,authenticate,logout,invite,...methods};
 }
 function mount(doc,options={}){
  const win=doc.defaultView||root,host=doc.getElementById('crm-root');
  const drafts=new Map();let app,query='',selected=null,first=true,paymentPending=null,funnelMode='stages';
  const el=(tag,attrs={},...children)=>{const n=doc.createElement(tag);for(const [k,v] of Object.entries(attrs)){if(k.startsWith('on'))n.addEventListener(k.slice(2),v);else if(k==='class')n.className=v;else if(k==='value')n.value=v;else if(k==='disabled'||k==='required')n[k]=Boolean(v);else n.setAttribute(k,v);}for(const child of children.flat(Infinity)){if(child==null)continue;n.append(typeof child==='object'?child:doc.createTextNode(String(child)));}return n;};
  const btn=(text,fn,attrs={})=>el('button',{type:'button',onclick:fn,...attrs},text);
  const p=text=>el('p',{},text),h=(text,level=2)=>el('h'+level,{},text);
  const panel=(title,...children)=>el('section',{class:'panel'},h(title),...children);
  const owner=()=>app.state.session?.actor?.role==='owner';
  const ws=()=>app.state.workspace||{customers:[],deals:[],tasks:[],employees:[],stages:[],analytics:{},meta:{}};
  const labelEmployee=id=>ws().employees.find(e=>e.id===id)?.name||'Не назначен';
  function ownCommit(path,body,result){
   if(!result?.deal||!Number.isInteger(body.revision))return;
   const prefix=path==='deals/update'?'deal-move-':path==='deals/move'?'deal-edit-':null;
   if(!prefix)return;const key=prefix+body.id;const revision=result.deal.revision;
   const draft=drafts.get(key);if(draft&&Number(draft.__revision)===body.revision)draft.__revision=revision;
   for(const f of host.querySelectorAll('form[data-form]'))if(f.dataset.form===key&&Number(f.dataset.revision)===body.revision)f.dataset.revision=String(revision);
  }
  function scopeKey(key){return key==='customer-edit'?key+':'+selected:key;}
  function recordRevision(key){if(key==='customer-edit')return ws().customers.find(c=>c.id===selected)?.revision;for(const prefix of ['deal-move-','deal-edit-'])if(key.startsWith(prefix))return ws().deals.find(d=>d.id===key.slice(prefix.length))?.revision;if(key.startsWith('task-reschedule-'))return ws().tasks.find(t=>t.id===key.slice(16))?.revision;return undefined;}
  function editRevision(key,fallback){const value=drafts.get(scopeKey(key))?.__revision;return value===undefined?fallback:Number(value);}
  function capture(){for(const form of host.querySelectorAll('form[data-form]')){if(form.dataset.dirty!=='1')continue;const values={};for(const input of form.elements)if(input.name&&input.type!=='password')values[input.name]=input.value;if(form.dataset.revision!==undefined)values.__revision=form.dataset.revision;drafts.set(form.dataset.draftKey,values);}}
  function field(label,name,value='',type='text',required=false,choices=null){let input;if(choices){input=el('select',{name,required},choices.map(([v,t])=>el('option',{value:v},t)));input.value=value??'';}else if(type==='textarea')input=el('textarea',{name,rows:3},value??'');else input=el('input',{name,type,value:value??'',required});return el('label',{},el('span',{},label),input);}
  function form(key,fields,submit,handler){const f=el('form',{'data-form':key,class:'entry-form'},fields,el('button',{type:'submit',class:'primary'},submit));const draftKey=scopeKey(key);f.dataset.draftKey=draftKey;const values=drafts.get(draftKey);const version=values?.__revision??recordRevision(key);if(version!==undefined)f.dataset.revision=String(version);if(values){f.dataset.dirty='1';for(const input of f.elements)if(input.name&&input.type!=='password'&&values[input.name]!==undefined)input.value=values[input.name];}for(const event of ['input','change'])f.addEventListener(event,()=>{f.dataset.dirty='1';});f.addEventListener('submit',async e=>{e.preventDefault();f.dataset.dirty='1';capture();try{const body=Object.fromEntries(new win.FormData(f));const ok=await handler(body);if(ok){drafts.delete(f.dataset.draftKey);render(false);}}catch(err){app.state.error=err.message;render();}});return f;}
  function assignment(value){return owner()?field('Ответственный','assigned_to',value||app.state.session.actor.id,'text',false,ws().employees.filter(x=>x.active).map(x=>[x.id,x.name])):null;}
  function customerFields(c={}){return [field('Название клиента','name',c.name,'text',true),field('Телефон','phone',c.phone),field('Почта / контакт из базы','email',c.email,'text'),assignment(c.assigned_to),field('Заметки','notes',c.notes,'textarea')];}
  const parseDate=value=>{const text=String(value).trim();if(!text)return null;const m=text.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?$/);if(!m)throw new Error('Дата: формат ГГГГ-ММ-ДД или ГГГГ-ММ-ДД ЧЧ:ММ');const [,y,mo,da,hh='00',mi='00']=m;const dt=new Date(Number(y),Number(mo)-1,Number(da),Number(hh),Number(mi));if(dt.getFullYear()!==Number(y)||dt.getMonth()!==Number(mo)-1||dt.getDate()!==Number(da))throw new Error('Такой даты не существует');return dt.toISOString();};
  const dayKey=value=>new Date(value).toISOString().slice(0,10);
  function customers(main){
   const c=ws().customers.find(x=>x.id===selected);
   if(c){main.append(btn('← К списку клиентов',()=>{selected=null;render();},{'data-action':'back-customers'}),el('div',{class:'page-heading'},h(c.name),el('span',{class:'muted'},'Версия '+c.revision)),el('div',{class:'split'},panel('Карточка клиента',form('customer-edit',customerFields(c),'Сохранить изменения',b=>app.customerUpdate({id:c.id,revision:editRevision('customer-edit',c.revision),...b}))),panel('Источник · только чтение',p('Статус источника: '+(c.source_status||'Не указан')),p('Происхождение: '+(c.origin==='manual'?'Добавлен вручную':c.origin||'Не указано')),p('Изменения CRM не меняют Google-таблицу.'),...(c.source_links||[]).map(link=>{const value=typeof link==='string'?link:link.url;try{const u=new URL(value);if(['https:','http:'].includes(u.protocol)&&!u.username&&!u.password)return el('a',{href:u.href,target:'_blank',rel:'noopener noreferrer'},'Открыть источник');}catch{}return null;}))));
    if(typeof renderCustomerDeals==='function')renderCustomerDeals(main,c);return;
   }
   const search=el('input',{type:'search',name:'customer-query',value:query,placeholder:'Название, телефон или email','aria-label':'Поиск клиентов',oninput:e=>{query=e.target.value;render();}});
   const filtered=ws().customers.filter(c=>[c.name,c.phone,c.email,c.source_status].join(' ').toLocaleLowerCase('ru').includes(query.toLocaleLowerCase('ru')));
   main.append(el('div',{class:'toolbar'},search,owner()?btn('Объединить существующую базу',()=>app.sourceSync(),{'data-action':'source-sync'}):null),p('Объединение копирует сохранённые источники в локальную CRM. Не отправляет сообщения и не изменяет Google.'),el('div',{class:'split'},panel('Клиенты · '+filtered.length,filtered.length?el('div',{class:'record-list'},filtered.map(c=>btn(el('span',{class:'record-body'},el('strong',{},c.name),el('span',{class:'muted'},[c.phone||'Телефон не указан',c.source_status||'Без статуса источника',labelEmployee(c.assigned_to)].join(' · '))),()=>{selected=c.id;render();},{'data-customer':c.id,class:'record'}))):p('Клиентов пока нет. Добавьте вручную или объедините существующую базу.')),panel('Новый клиент',form('customer-create',customerFields(),'Создать клиента',app.customerCreate))));
  }
/* Added operational CRM views. Inserted into crm-app.js by the recovery step. */
  const uuid=()=>win.crypto.randomUUID();
  const customerName=id=>ws().customers.find(c=>c.id===id)?.name||'Клиент недоступен';
  const localDate=value=>{if(!value)return 'Без срока';const d=new Date(value);return Number.isNaN(d.getTime())?'Некорректная дата':d.toLocaleString('ru-RU');};
  function moneyField(label='Стоимость, ₽',name='amount',value=''){return field(label,name,value,'text');}
  function dealFields(customerId=''){return [field('Клиент','customer_id',customerId||ws().customers[0]?.id||'','text',true,ws().customers.map(c=>[c.id,c.name])),field('Услуга / заказ','title','','text',true),moneyField(),field('Источник сделки','source','manual'),field('Метка рекламной кампании','campaign_id','')];}
  function dealCard(d){
   const stage=ws().stages.find(s=>s.id===d.stage);const node=el('article',{class:'deal-card'},el('div',{class:'record-heading'},h(d.title,3),el('span',{class:'stage-label'},stage?.title||d.stage)),p(customerName(d.customer_id)),p('Стоимость: '+formatMoney(d.amount_kopeks)),p('Записано оплат: '+formatMoney(d.received_kopeks??0)));
   node.style.setProperty('--stage-color',/^#[a-f0-9]{6}$/i.test(stage?.color||'')?stage.color:'#eaf1f8');
   node.append(form('deal-move-'+d.id,[field('Этап','stage',d.stage,'text',true,ws().stages.map(s=>[s.id,s.title])),field('Комментарий к переходу','note','')],'Изменить этап',b=>moveDeal(d,b)));
   const edit=el('details',{},el('summary',{},'Изменить заказ и стоимость'),form('deal-edit-'+d.id,[field('Название','title',d.title,'text',true),moneyField('Стоимость, ₽','amount',d.amount_kopeks==null?'':String(d.amount_kopeks/100))],'Сохранить заказ',b=>{const {amount,...rest}=b;return app.dealUpdate({id:d.id,revision:editRevision('deal-edit-'+d.id,d.revision),...rest,amount_kopeks:parseMoney(amount)});}));node.append(edit);
   if(owner())node.append(el('details',{},el('summary',{},'Записать фактически полученную оплату'),p('Это ручной учёт, не подтверждение банка. Смена этапа не создаёт оплату.'),form('payment-'+d.id,[moneyField('Получено, ₽'),field('Дата и время получения','paid_at','','datetime-local',true),field('Основание / номер платежа','reference','')],'Записать оплату',b=>app.paymentRecord({deal_id:d.id,amount_kopeks:parseMoney(b.amount),paid_at:parseDate(b.paid_at),reference:b.reference,operation_key:uuid()}))));
   if(d.report_items?.length)node.append(reportDetails(d));
   const history=el('details',{},el('summary',{},'История сделки · '+(d.history||[]).length));for(const e of [...(d.history||[])].reverse())history.append(p(localDate(e.created_at)+' · '+(e.type==='report_history_imported'?'Добавлен отчёт':e.type||e.event_type||'Изменение')+(e.data?.note?' · '+e.data.note:'')));node.append(history);
   return node;
  }
  function reportDetails(d){
   const labels={visible:'Виден в общей ленте',hidden:'Скрыт из ленты, доступен по прямой ссылке',unknown:'Статус не подтверждён',unverified:'Есть в учёте; публикация отдельно не проверена'};
   const details=el('details',{},el('summary',{},'Отзывы из отчёта · '+d.report_items.length),p(d.report_project+' · '+d.report_period+' · '+d.report_tab),p('Отчётные строки не подтверждают оплату клиентом. Видимость указана на дату проверки.'));
   details.append(el('a',{href:d.report_url,target:'_blank',rel:'noopener noreferrer'},'Открыть исходный отчёт'));
   const list=el('div',{class:'source-review-list'});
   for(const r of d.report_items){const item=el('article',{class:'source-review'},h('Строка '+r.source_row+' · '+(r.author||'Имя не указано'),3),p([r.date,r.address].filter(Boolean).join(' · ')),p(r.text),p(labels[r.visibility]||labels.unverified),r.checked_at?p('Проверка: '+localDate(r.checked_at)):null);try{const u=new URL(r.review_url);if(['https:','http:'].includes(u.protocol)&&!u.username&&!u.password)item.append(el('a',{href:u.href,target:'_blank',rel:'noopener noreferrer'},'Открыть отзыв'));}catch{}list.append(item);}details.append(list);return details;
  }
  function moveDeal(deal,body){
   const d=ws().deals.find(x=>x.id===deal.id)||deal;
   if(body.stage==='paid'&&(d.amount_kopeks==null||(d.amount_kopeks>0&&d.received_kopeks<d.amount_kopeks))){
    if(!owner()){app.state.error='Фактическую оплату записывает владелец.';render();return false;}
    if(d.amount_kopeks==null){app.state.error='Сначала укажите и сохраните стоимость заказа.';render();return false;}
    paymentPending={id:d.id,key:uuid()};render();return false;
   }
   return app.dealMove({id:d.id,revision:editRevision('deal-move-'+d.id,d.revision),...body});
  }
  function paymentConfirmation(main){
   if(!paymentPending)return;const d=ws().deals.find(x=>x.id===paymentPending.id);if(!d)return;
   const now=new Date(),local=new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,16);
   const section=panel('Подтвердите получение оплаты',p(customerName(d.customer_id)+' · '+d.title),p('В аналитике появится фактическая оплата. Подтвердите только если деньги уже получены.'),form('confirm-payment-'+d.id,[moneyField('Получено, ₽','amount',String((d.outstanding_kopeks??0)/100)),field('Когда получены деньги','paid_at',local,'datetime-local',true),field('Основание / номер платежа','reference',''),el('label',{},el('input',{type:'checkbox',name:'confirmed',required:true}),'Деньги действительно получены')],'Подтвердить получение оплаты',async b=>{
    if(!b.confirmed)throw new Error('Подтвердите, что деньги получены');const ok=await app.paymentRecord({deal_id:d.id,amount_kopeks:parseMoney(b.amount),paid_at:parseDate(b.paid_at),reference:b.reference,operation_key:paymentPending.key});
    if(ok){paymentPending=null;drafts.delete('deal-move-'+d.id);for(const f of host.querySelectorAll('form[data-form]'))if(f.dataset.form==='deal-move-'+d.id)delete f.dataset.dirty;}return ok;
   }),btn('Отмена',()=>{paymentPending=null;render();}));section.setAttribute('role','region');section.setAttribute('aria-label','Подтверждение оплаты');main.prepend(section);
  }
  function renderCustomerDeals(main,c){
   main.append(panel('Заметки из исходной базы',...Object.entries(c.source_fields||{}).filter(([k])=>['Примечание','Вердикт'].includes(k)).map(([k,v])=>p(k+': '+v))),panel('Заказы клиента',...(ws().deals.filter(d=>d.customer_id===c.id).map(dealCard))));
   main.append(panel('Новая сделка',form('deal-create-customer-'+c.id,dealFields(c.id),'Создать заказ',b=>{const {amount,campaign_id,...rest}=b;return app.dealCreate({...rest,amount_kopeks:parseMoney(amount),...(campaign_id?{campaign_id}: {})});})));
  }
  function funnel(main){
   if(!ws().customers.length){main.append(panel('Сначала добавьте клиента',p('Создайте клиента в разделе «Клиенты» или объедините сохранённую базу.')));return;}
   main.append(el('details',{class:'panel'},el('summary',{},'Новая сделка'),form('deal-create',dealFields(),'Создать сделку',b=>{const {amount,campaign_id,...rest}=b;return app.dealCreate({...rest,amount_kopeks:parseMoney(amount),...(campaign_id?{campaign_id}: {})});})),p('Этапы меняют реальные записи CRM. Оплата учитывается отдельно; исторические статусы Google не создают продажи.'));
   const reported=ws().deals.filter(d=>d.report_items?.length);if(reported.length)main.append(el('div',{class:'selection-bar'},btn('Воронка по этапам',()=>{funnelMode='stages';render();}),btn('Заказы из отчётов · '+reported.length,()=>{funnelMode='reports';render();})));if(funnelMode==='reports'){main.append(panel('Помесячные заказы и отзывы',...reported.sort((a,b)=>a.report_period.localeCompare(b.report_period)||a.report_project.localeCompare(b.report_project)).map(dealCard)));return;}
   const board=el('div',{class:'funnel-board','aria-label':'Воронка продаж'});for(const stage of ws().stages){const deals=ws().deals.filter(d=>d.stage===stage.id);const column=el('section',{class:'funnel-column'},h(stage.title+' · '+deals.length,2),...deals.map(dealCard));column.style.setProperty('--stage-color',/^#[a-f0-9]{6}$/i.test(stage.color)?stage.color:'#eaf1f8');board.append(column);}main.append(board);
  }
  function taskCard(t){const overdue=t.status==='open'&&t.due_at&&new Date(t.due_at)<new Date();return el('article',{class:'task-card'+(overdue?' overdue':'')},el('div',{class:'record-heading'},h(t.title,3),el('span',{class:'stage-label'},t.status==='done'?'Выполнено':overdue?'Просрочено':'Открыто')),p(localDate(t.due_at)+' · '+labelEmployee(t.assigned_to)),t.customer_id?p(customerName(t.customer_id)):null,t.status==='open'?btn('Выполнено',()=>app.taskUpdate({id:t.id,revision:t.revision,status:'done'}),{'data-complete':t.id,class:'primary'}):null,form('task-reschedule-'+t.id,[field('Новый срок','due_at','','datetime-local',true)],'Изменить срок',b=>app.taskUpdate({id:t.id,revision:editRevision('task-reschedule-'+t.id,t.revision),due_at:parseDate(b.due_at)})));}
  function tasks(main){main.append(panel('Добавить задачу',form('task-create',[field('Что сделать','title','','text',true),field('Срок','due_at','','datetime-local'),field('Клиент (необязательно)','customer_id','','text',false,[['','Без клиента'],...ws().customers.map(c=>[c.id,c.name])]),assignment()],'Создать задачу',b=>{const {due_at,customer_id,...rest}=b;return app.taskCreate({...rest,...(due_at?{due_at:parseDate(due_at)}:{}),...(customer_id?{customer_id}:{})});})),panel('Задачи · '+ws().tasks.length,...(ws().tasks.length?ws().tasks.map(taskCard):[p('Задач пока нет.')])));}
  function today(main){const open=ws().tasks.filter(t=>t.status==='open');const due=open.filter(t=>t.due_at&&new Date(t.due_at)<=new Date(new Date().setHours(23,59,59,999)));main.append(panel('Сегодня и просроченные · '+due.length,...(due.length?due.map(taskCard):[p('Нет задач с наступившим сроком. Это не означает, что все сделки обработаны.')])));const unscheduled=open.filter(t=>!t.due_at);if(unscheduled.length)main.append(panel('Без срока · '+unscheduled.length,...unscheduled.map(taskCard)));main.append(panel('Контроль рабочего места',p('Открытых задач: '+open.length),p('Сделок: '+ws().deals.length),p('Отправка компаниям не включена. Напоминания пока внутри CRM; круглосуточный запуск отдельно не настроен.')));}
  function barChart(items,label,value,title){const figure=el('figure',{class:'chart'},el('figcaption',{},title));const ns='http://www.w3.org/2000/svg';const svg=doc.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 720 '+Math.max(80,items.length*48));svg.setAttribute('role','img');svg.setAttribute('aria-label',title);const max=Math.max(1,...items.map(i=>Number(i[value])||0));items.forEach((item,index)=>{const text=doc.createElementNS(ns,'text');text.setAttribute('x','0');text.setAttribute('y',String(index*48+22));text.textContent=String(item[label]);const rect=doc.createElementNS(ns,'rect');rect.setAttribute('x','250');rect.setAttribute('y',String(index*48+5));rect.setAttribute('width',String(380*(Number(item[value])||0)/max));rect.setAttribute('height','22');rect.setAttribute('rx','3');const number=doc.createElementNS(ns,'text');number.setAttribute('x','640');number.setAttribute('y',String(index*48+22));number.textContent=String(item[value]);svg.append(text,rect,number);});figure.append(svg);return figure;}
  function analytics(main){
   const a=ws().analytics||{};const cards=el('div',{class:'metric-strip'},panel('Получено по записям CRM',p(formatMoney(a.received_kopeks??0))),panel('Остаток известной стоимости',p(formatMoney(a.outstanding_kopeks??0))),panel('Полностью оплаченные сделки',p(a.conversion?.denominator?Math.round(a.conversion.rate*100)+'%':'Нет данных')));main.append(p(ws().meta?.ledger_note||'Учёт в CRM с момента подключения; исторические оплаты не загружены.'),cards);
   if(ws().deals.length){main.append(barChart(ws().stages.map(s=>({title:s.title,count:a.stage_counts?.[s.id]||0})),'title','count','Распределение сделок по текущим этапам — не переходная конверсия'));}else main.append(panel('Нет данных',p('Графики появятся после создания сделок. Исторические контакты не считаются новыми продажами.')));
   const rh=a.review_history;
   if(rh?.rows)main.append(panel('История отзывов из отчётов',p('Всего строк: '+rh.rows+' · заказов с отчётами: '+rh.orders),p('Видны в ленте: '+rh.visible+' · скрыты: '+rh.hidden+' · статус не подтверждён: '+rh.unknown+' · отдельно не проверены: '+rh.unverified),barChart(rh.months,'title','rows','Отзывы по месяцам — объём из отчётов'),...(rh.projects||[]).map(g=>p(g.title+' · '+g.rows)),p('Это объём работ по исходным отчётам, не сумма полученных денег. Оплаты и стоимость заказов учитываются отдельно.')));
   if(a.sales_series?.length)main.append(barChart(a.sales_series.map(x=>({date:x.date,roubles:x.received_kopeks/100})),'date','roubles','Полученные оплаты по датам, ₽'));
   if(a.conversion)main.append(p((a.conversion.definition||'')+' · '+a.conversion.numerator+' / '+a.conversion.denominator));
   main.append(panel('Сотрудники',...(a.employee_totals||[]).map(e=>p(e.name+' · сделок '+e.deals_count+' · открытых задач '+e.tasks_open+' · записано оплат '+formatMoney(e.received_kopeks))),p('Показатели относятся к текущему ответственному. Историческая эффективность за период пока не вычисляется.')));
   main.append(panel('Реклама и источники',...(a.campaign_metrics?.length?a.campaign_metrics.map(c=>p(c.campaign_id+' · сделки '+c.deals_count+' · оплаты '+formatMoney(c.received_kopeks)+' · реклама '+formatMoney(c.ad_spend_kopeks)+' · ROMI не рассчитан: полнота затрат и атрибуция не подтверждены')):[p('Нет привязанных рекламных кампаний. Окупаемость не выдумывается.')])));
   if(owner())main.append(panel('Расходы по названию',...(a.expense_name_totals?.length?a.expense_name_totals.map(e=>p(e.name+' · '+formatMoney(e.amount_kopeks)+' · записей: '+e.count)):[p('Расходов пока нет. Одинаковые названия суммируются; разные названия учитываются отдельно.')])));
   if(owner())main.append(panel('Записать фактический расход',form('expense-record',[field('Название расхода','name','','text',true),moneyField('Расход, ₽'),field('Дата и время','incurred_at','','datetime-local',true),field('Категория учёта','kind','other','text',true,[['ad','Реклама'],['direct','Прямые расходы'],['other','Прочее']]),field('Кампания / источник','campaign_id',''),field('Комментарий','note','')],'Записать расход',b=>{const {amount,incurred_at,campaign_id,...rest}=b;return app.expenseRecord({...rest,amount_kopeks:parseMoney(amount),incurred_at:parseDate(incurred_at),...(campaign_id?{campaign_id}:{}),operation_key:uuid()});})));
  }
  function renderAuth(main){const token=inviteToken(win.location.href);if(token){main.append(panel('Приглашение менеджера',p('Пароль задаётся здесь и не передаётся владельцу или в чат.'),form('invite-accept',[field('Ваш пароль, от 12 символов','password','','password',true)],'Принять приглашение',async b=>{const ok=await app.authenticate('accept-invite',{token,password:b.password});if(ok)win.history.replaceState(null,'','/crm');return ok;})));}else main.append(panel('Вход',form('auth-login',[field('Логин','login','','text',true),field('Пароль','password','','password',true)],'Войти',b=>app.authenticate('login',b))));}
  function access(main){
   if(!owner()){main.append(panel('Ваш доступ',p('Доступны назначенные вам клиенты, сделки, задачи и документы. Управление сотрудниками и оплатами доступно владельцу.')));return;}
   if(app.state.session.setup_required){main.append(panel('Настроить вход владельца',p('После настройки для доступа к базе потребуется вход. Менеджер получает отдельный аккаунт. Не используйте пароль от почты или Telegram.'),form('auth-setup',[field('Ваше имя','name','Дима','text',true),field('Логин','login','','text',true),field('Новый пароль, от 12 символов','password','','password',true)],'Создать вход владельца',b=>app.authenticate('setup',b))));return;}
   main.append(panel('Пригласить менеджера',p('Приглашение одноразовое. Менеджер задаёт свой пароль и видит только назначенные записи. Ссылка на 127.0.0.1 работает только на этом компьютере; удалённый доступ ещё не опубликован.'),form('manager-invite',[field('Имя менеджера','name','','text',true),field('Логин менеджера','login','','text',true)],'Создать приглашение',app.invite)));
   if(app.state.invitation){const url=new URL(app.state.invitation.invite_path,win.location.origin).href;main.append(panel('Одноразовое приглашение',p('Передайте менеджеру лично. Не публикуйте ссылку.'),el('input',{type:'text',value:url,readonly:'readonly','aria-label':'Ссылка приглашения'}),p('Действует до '+localDate(app.state.invitation.expires_at))));}
   main.append(panel('Сотрудники',...ws().employees.map(e=>p(e.name+' · '+(e.role==='owner'?'Владелец':'Менеджер')+' · '+(e.active?'Активен':'Отключён')))));
  }
  function documents(main){
   main.append(panel('Документы сделки',p('Шаблон договора — ПРОЕКТ / НЕ СОГЛАСОВАН. Создание файла не означает подписание, отправку или оплату. Доступен DOCX; PDF пока не подключён.')));
   if(!app.state.config){main.append(btn('Загрузить документы и настройки',()=>app.loadDocuments()));return;}
   const config=app.state.config;
   if(owner())main.append(el('details',{class:'panel'},el('summary',{},'Реквизиты исполнителя — заполнить один раз'),form('issuer',Object.entries({legal_name:'Наименование исполнителя',tax_id:'ИНН',legal_address:'Адрес',bank_details:'Банковские реквизиты',signatory:'Подписант'}).map(([k,label])=>field(label,k,config.issuer?.[k]||'',k==='bank_details'?'textarea':'text')),'Сохранить реквизиты',app.saveIssuer)));
   main.append(panel('Сформировать проект договора',form('document-generate',[field('Сделка','deal_id',ws().deals[0]?.id||'','text',true,ws().deals.map(d=>[d.id,d.title+' · '+customerName(d.customer_id)]))],'Сформировать DOCX',b=>app.generateDocument({deal_id:b.deal_id,template_id:'service_contract',draft:true,operation_key:uuid()}))));
   main.append(panel('Реквизиты заказчика',p('Сохраняются отдельно от исходной Google-базы. Выберите сделку и заполните данные заказчика.'),form('customer-requisites',[field('Сделка','deal_id',app.state.customerRequisites?.deal_id||ws().deals[0]?.id||'','text',true,ws().deals.map(d=>[d.id,d.title])),...Object.entries({legal_name:'Юридическое наименование заказчика',tax_id:'ИНН заказчика',legal_address:'Адрес заказчика',signatory:'Подписант',bank_details:'Банковские реквизиты заказчика'}).map(([k,label])=>field(label,k,app.state.customerRequisites?.requisites?.[k]||'',k==='bank_details'?'textarea':'text'))],'Сохранить реквизиты заказчика',b=>app.saveCustomerRequisites(b))));
   const requisitesSelect=main.querySelector('[data-form=customer-requisites] [name=deal_id]');if(requisitesSelect)requisitesSelect.addEventListener('change',async e=>{if(await app.loadCustomerRequisites(e.target.value)){drafts.delete('customer-requisites');render(false);}});
   main.append(panel('Сформированные версии',...(app.state.documents?.length?app.state.documents.map(d=>{const url=safeDownload(d.download_url);return el('article',{class:'record'},h('Проект '+d.number,3),p('Версия шаблона '+d.template_version+' · '+localDate(d.created_at)),url?el('a',{href:url},'Скачать DOCX'):p('Ссылка недоступна'));}):[p('Документы ещё не сформированы.')])));
  }
  function search(main){
   if(!owner()){main.append(p('Поиск доступен только владельцу.'));return;}
   main.append(p('Отбирайте компании здесь. Кнопка «Добавить выбранные в CRM» создаёт карточки в общей базе без повторного переноса. Google не изменяется, сообщения не отправляются.'),el('iframe',{src:'/search',title:'Поиск клиентов · Яндекс Карты и Google',class:'search-frame','data-search-frame':'true'}));
  }
  function render(save=true){
     if(!app)return;if(save)capture();const active=doc.activeElement;const focusName=active?.name;const focusForm=active?.form?.dataset.form;const start=active?.selectionStart;
   const s=app.state;host.replaceChildren();
   const header=el('header',{class:'topbar'},el('a',{class:'brand',href:'/crm'},el('span',{class:'brand-mark','aria-hidden':'true'},'★★★★★'),'Repustar ',el('strong',{},'CRM')),el('span',{class:'workspace-label'},'Рабочее пространство'),s.session?.actor?el('div',{class:'identity'},el('span',{},s.session.actor.name+' · '+(owner()?'Владелец':'Менеджер')),s.session.auth_mode==='authenticated'?btn('Выйти',()=>app.logout()):null):null);
   const messages=el('div',{class:'messages'},s.error?el('div',{role:'alert',class:'message error'},s.error,btn('Обновить данные',()=>app.refresh())):null,s.notice?el('div',{role:'status',class:'message success'},s.notice):null,s.busy?el('div',{role:'status',class:'message'},'Сохраняем… Не закрывайте страницу.'):null);
   const main=el('main',{id:'main-content',tabindex:'-1'});host.append(header);
   if(!s.session){main.append(h('Открываем рабочее пространство'),p('Проверяем доступ…'));host.append(main);return;}
   if(!s.session.actor){host.append(messages,main);main.append(h('Вход в CRM'),p('Войдите в учётную запись владельца или менеджера.'));if(typeof renderAuth==='function')renderAuth(main);return;}
   const nav=el('nav',{'aria-label':'Разделы CRM'},Object.entries(views).filter(([key])=>key!=='search'||owner()).map(([key,title])=>btn(title,()=>{app.navigate(key);if(key==='documents')app.loadDocuments();},{'data-view':key,'aria-current':s.view===key?'page':'false'})),owner()?el('div',{class:'nav-bottom'},p('Поиск, Google-база и тестовая переписка — в разделе «Поиск клиентов». Отправки компаниям по-прежнему запрещены.')):p('Доступны только назначенные вам записи.'));
   if(s.session.auth_mode==='local_owner')main.append(el('div',{class:'message local'},'Локальный владелец · доступ только с этого компьютера. Пароль ещё не настроен. ',btn('Настроить доступ',()=>app.navigate('access'))));
   main.append(el('div',{class:'page-heading'},el('div',{},el('span',{class:'eyebrow'},'ОПЕРАЦИИ / '+(owner()?'ВСЯ CRM':'МОИ ЗАПИСИ')),h(views[s.view],1)),btn('Обновить',()=>app.refresh(),{'data-action':'refresh'})),messages);
   if(!s.workspace)main.append(panel('Данные недоступны',p('Не удалось прочитать рабочее пространство. Повторите загрузку.')));else ({customers,search,today,analytics,funnel,tasks,documents,access}[s.view]||(()=>main.append(p('Неизвестный раздел'))))(main);
   if(paymentPending)paymentConfirmation(main);
   host.append(el('div',{class:'workspace'},nav,main));for(const b of host.querySelectorAll('button[type="submit"],input,select,textarea'))b.disabled=s.busy;
   if(focusName){const candidates=host.querySelectorAll('[name]');const target=[...candidates].find(x=>x.name===focusName&&x.form?.dataset.form===focusForm);if(target){target.focus();if(typeof start==='number'&&['text','search','email','tel'].includes(target.type))try{target.setSelectionRange(start,start);}catch{}}}
  }
  app=createController({...options,changed:()=>render(),committed:ownCommit});doc.defaultView?.addEventListener('message',event=>{const frame=host.querySelector('[data-search-frame]');if(event.origin===doc.defaultView.location.origin&&frame&&event.source===frame.contentWindow&&event.data?.type==='repustar-crm-imported')app.refresh();});const ready=app.load();render();return {...app,ready};
 }
 const api={createController,mount,views,parseMoney,formatMoney,safeDownload,inviteToken};if(typeof module!=='undefined'&&module.exports)module.exports=api;root.RepustarCRM=api;if(root.document&&root.document.getElementById('crm-root'))api.mount(root.document);
})(typeof window!=='undefined'?window:globalThis);
