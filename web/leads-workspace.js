/* Lead operating surface. No provider access, sends, HTML interpolation or automatic writes.
 * mount(document,{root, apiBase?, selection?:{job_id,keys}}) => {reload,destroy,setSelection}.
 * Parent owns shared shell/navigation and must mount this only on its leads route.
 */
(function (global) {
  'use strict';
  const STATUS = {new:'Новый',prepared:'Подготовлен',followup:'Повторный контакт',client:'Клиент',declined:'Отказ',blocked:'Стоп-лист'};
  const REPLY = {not_checked:'Не проверено',not_contacted:'Нет исходящих в охвате',waiting:'Ожидаем ответ',replied:'Есть входящее'};
  const CHANNEL = {telegram:'Telegram',telegram_channel:'Telegram-канал',telegram_bot:'Telegram-боты',whatsapp:'WhatsApp',email:'Почта',phone:'Телефон',vk:'VK',vk_community:'VK-сообщество'};
  const STORE = 'repustar.leads.view.v1';
  const SOURCE = {yandex:'Яндекс Карты',google:'Google Карты','2gis':'2ГИС'};
  const categories = facts => (Array.isArray(facts.categories)?facts.categories:[facts.categories||facts.category||'']).flatMap(v=>String(v).split(/[;,]/)).map(v=>v.trim()).filter(Boolean).join(' · ');
  const localDate = stamp => {const d=new Date(stamp);return stamp&&!Number.isNaN(d.valueOf())?d.toLocaleDateString('ru-RU'):'Неизвестно';};
  const replyLabel = reply => reply?.observed_reply && reply.state!=='replied'
    ? 'Есть входящее в сохранённой истории · Актуальность не подтверждена'
    : (REPLY[reply?.state]||'Не проверено')+(reply?.stale?' · Данные устарели':'');
  function mount(doc, options = {}) {
    const root = options.root || doc.querySelector('#leads-workspace');
    if (!root) throw new Error('Lead workspace root required');
    const win = doc.defaultView, base = options.apiBase || '/api/lead-workspace';
    const historyAPI=options.historyAPI, store=historyAPI?'repustar.mailings.history-view.v1':STORE;
    let historyEntries=[],historyCatalogEntries=[],historyNicheCatalog=[],nicheCatalogOpen=false,visibleEntries=[],companySearch=null;
    let mailingSaved={};try{mailingSaved=JSON.parse(win.localStorage.getItem('repustar.mailings.compose.v2')||'{}');}catch(_){}
    const checked=new Map((mailingSaved.selection||[]).map(v=>[v.key,v]));
    const channelDrafts=mailingSaved.drafts||{},channelAccounts=mailingSaved.accounts||{},channelSubjects=mailingSaved.subjects||{};
    const persistMailing=()=>{try{win.localStorage.setItem('repustar.mailings.compose.v2',JSON.stringify({selection:[...checked.values()],drafts:channelDrafts,accounts:channelAccounts,subjects:channelSubjects}));}catch(_){}};
    let saved = {}; try { saved = JSON.parse(win.localStorage.getItem(store) || '{}'); } catch (_) {}
    let filters = saved.filters || {}, selected = saved.selected || null, rows = [], detail = null;
    if(historyAPI){
      let prior={},seed={};
      try{prior=JSON.parse(win.localStorage.getItem(STORE)||'{}');seed=JSON.parse(win.localStorage.getItem('repustar.simple.history-filters.v1')||'{}');}catch(_){}
      let source='';try{const value=win.localStorage.getItem('repustar.simple.provider');if(Object.hasOwn(SOURCE,value))source=value;}catch(_){}
      const restored=saved.filters||{...prior.filters,...seed};
      filters={...historyAPI.historyFilterDefaults,source,...historyAPI.restoreContactFilters(restored)};
      delete filters.account; // Retired filter must not silently constrain restored views.
      selected=Object.hasOwn(saved,'selected')?saved.selected:(prior.selected??null);
    }
    let selectedJob = historyAPI ? saved.selectedJob || null : null;
    let epoch = 0, listEpoch = 0, disposed = false, selection = options.selection, timer;
    function loadCatalogChannels(force){
      const now=Date.now();
      if(!force&&catalogFresh())return;
      win.__rwCatalogFetched=now;
      win.fetch('/api/messages/lead-catalog',{cache:'no-store',headers:{'X-Repustar-Request':'1'}})
        .then(r=>r.ok?r.json():Promise.reject(new Error('catalog')))
        .then(d=>{
          const map=new Map();
          for(const item of d.items||[]){
            const ch=item.channels||{};
            const fields=(item.edit&&item.edit.fields)||{};
            // Карточка «Лидов» мержит правки каталога поверх каналов — здесь так же.
            const vk=(Array.isArray(fields.vk)&&fields.vk.length)?fields.vk:(ch.vk||[]);
            const vkc=(Array.isArray(fields.vk_community)&&fields.vk_community.length)?fields.vk_community:(ch.vk_community||[]);
            if(vk.length||vkc.length)map.set((item.source||'')+'|'+(item.key||''),{vk,vk_community:vkc});
          }
          win.__rwCatalogChannels=map;
          if(disposed)return;
          root.dispatchEvent(new win.Event('mailing-vk-selection-render'));
          renderList();
        }).catch(()=>{});
    }
    // Каталог правок карточек хранится на window: страница может держать
    // несколько экземпляров воркспейса, данные должны быть общими.
    const catalogGet=()=>win.__rwCatalogChannels||null;
    const catalogFresh=()=>Date.now()-(win.__rwCatalogFetched||0)<30000;
    let accounts = [], activeThread = null, refreshTimer, refreshTask = null, syncBusy = false, pageHidden = false;
    const accountLabel = id => accounts.find(a=>a.id===id)?.label || 'Сохранённый аккаунт';
    function stopRefresh(){win.clearTimeout(refreshTimer);refreshTask=null;}
    function scheduleRefresh(task,delay=30000){
      if(historyAPI)return; // History/draft navigation never grants a provider read.
      win.clearTimeout(refreshTimer);refreshTask=task;
      if(!disposed&&!pageHidden&&!doc.hidden)refreshTimer=win.setTimeout(()=>{if(refreshTask===task)task();},Math.max(30000,delay));
    }
    function visibility(){win.clearTimeout(refreshTimer);if(!doc.hidden&&!pageHidden&&refreshTask)scheduleRefresh(refreshTask);}
    function pagehide(){pageHidden=true;stopRefresh();for(const c of requests)c.abort();}
    const requests = new Set();
    const el = (tag, text, cls) => { const n=doc.createElement(tag); if(text !== undefined)n.textContent=text; if(cls)n.className=cls; return n; };
    const contactAPI=historyAPI||win.SimpleParser;
    function contactItems(target,row,channels){
      const seen=new Set();
      for(const channel of ['phone','email','telegram','whatsapp','vk']){
        const values=channels?.[channel]||row?.[channel==='phone'?'phones':channel==='email'?'emails':channel]||[];
        for(const value of Array.isArray(values)?values:[]){
          if(typeof value!=='string')continue;
          const identity=contactAPI?.publicContactIdentity(channel,value),key=channel+':'+(identity||value);if(seen.has(key))continue;seen.add(key);
          if(!identity&&channel!=='phone')continue;
          const item=el('div',undefined,'public-contact-item');item.style.minWidth='0';item.style.overflowWrap='anywhere';
          const href=channel==='email'?'mailto:'+encodeURIComponent(value.replace(/^mailto:/i,'')).replace('%40','@'):channel==='phone'?'tel:'+value.replace(/^tel:/i,'').replace(/[^+0-9]/g,''):value;
          const caption=contactAPI?.publicContactCaption(row,channel,value)||value;
          const node=identity?safeLink(caption,href):el('span',value);
          contactAPI?.decorateSocialContact(doc,node,row,channel,value);
          item.append(node);contactAPI?.appendPublicContactLabels(doc,item,row,channel,value);target.append(item);
        }
      }
    }
    const button = (text, fn, cls) => { const b=el('button',text,cls); b.type='button'; b.addEventListener('click',fn); return b; };
    const remember = () => { try { win.localStorage.setItem(store,JSON.stringify({filters,selected,...(historyAPI?{selectedJob}:{})})); } catch (_) {} };
    const errorText = e => e.message || 'Не удалось загрузить локальные данные';
    async function request(path, method='GET', body) {
      const controller = new AbortController(); requests.add(controller);
      const timeout=win.setTimeout(()=>controller.abort(),method==='POST'?60000:15000);
      try {
        const response=await win.fetch(base+path,{method,signal:controller.signal,cache:'no-store',headers:{'Content-Type':'application/json','X-Repustar-Request':'1'},...(body===undefined?{}:{body:JSON.stringify(body)})});
        const data=await response.json();
        if(!response.ok)throw new Error(data.message || (response.status===409?'Карточка изменилась. Обновите её; несохранённый текст оставлен в полях.':'Запрос не выполнен ('+response.status+')'));
        return data;
      } finally {win.clearTimeout(timeout); requests.delete(controller);}
    }
    function safeLink(label, raw) {
      try {
        const url=new URL(raw);
        if(!['http:','https:','mailto:','tel:'].includes(url.protocol) || url.username || url.password)return el('span',label);
        const a=el('a',label);a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';return a;
      } catch (_) { return el('span',label); }
    }
    function field(parent,label,name,value,type='text',choices) {
      const wrap=el('label',label), node=el(choices?'select':type==='textarea'?'textarea':'input');
      if(choices)for(const [v,t]of choices){const o=el('option',t);o.value=v;node.append(o);}
      else if(type!=='textarea')node.type=type;
      node.name=name;node.value=value ?? '';wrap.append(node);parent.append(wrap);return node;
    }
    root.replaceChildren();root.classList.add('lw-workspace');
    const heading=el('header',undefined,'lw-heading');
    const title=el('div');title.append(el('h1',historyAPI?'Рассылка':'Лиды и диалоги'));if(historyAPI)title.append(el('p','Компании из истории · подготовка обращений по каналам','lw-muted'));
    const back=safeLink('К поиску',new URL(options.backUrl || '/#/',win.location.href).href);back.removeAttribute('target');
    heading.append(title,back);if(!historyAPI)root.append(heading);
    const top=el('div',undefined,'lw-toolbar');
    const importButton=button('Добавить выбранные компании',async()=>{
      if(!selection?.keys?.length)return;
      importButton.disabled=true;
      try {await request('/import','POST',selection);notice.textContent='Выбранные компании добавлены';await reload();}
      catch(e){notice.textContent=errorText(e);}finally{importButton.disabled=!selection?.keys?.length;}
    },'primary');
    importButton.disabled=!selection?.keys?.length;
    if(!historyAPI){top.append(importButton,button('Обновить список',()=>reload()));root.append(top);}
    const notice=el('p','','lw-notice');notice.setAttribute('role','status');root.append(notice);
    const form=el('form',undefined,'lw-filters');form.addEventListener('submit',e=>e.preventDefault());
    if(historyAPI){
      root.classList.add('lw-history');importButton.hidden=true;
      const check=(parent,label,name)=>{const wrap=el('label',label),input=el('input');input.type='checkbox';input.name=name;input.checked=filters[name]===true;wrap.prepend(input);parent.append(wrap);return input;};
      field(form,'Город','city',filters.city);
      const nicheSearch=field(form,'Ниши','queries',(filters.queries||[]).join('; '),'search');nicheSearch.placeholder='Клиники, мебель или название…';
      field(form,'Дата поиска с','date_from',filters.date_from,'date');field(form,'по','date_to',filters.date_to,'date');
      field(form,'Источник','source',filters.source,'text',[['','Все источники'],...Object.entries(SOURCE)]);
      const conditions=el('div',undefined,'lw-filter-grid');
      for(const [metric,label]of [['rating','Рейтинг'],['reviews','Отзывы'],['branches','Филиалы']]){
        const group=el('div',undefined,'lw-history-range');group.setAttribute('role','group');group.setAttribute('aria-label',label);const enabled=check(group,label,metric+'_enabled');
        const inputs=[];
        for(const [bound,text]of [['min','от'],['max','до']]){const input=field(group,label+' '+text,metric+'_'+bound,filters[metric+'_'+bound],'number');input.min='0';input.step=metric==='rating'?'0.1':'1';input.disabled=!enabled.checked;inputs.push(input);}
        enabled.addEventListener('change',()=>{for(const input of inputs)input.disabled=!enabled.checked;});conditions.append(group);
      }
      check(conditions,'Без рейтинга','include_unrated');check(conditions,'Без сайта','site_enabled');check(conditions,'Есть телефон','phone_required');form.append(conditions);
      const contacts=el('fieldset',undefined,'mw-contact-filter');contacts.append(el('legend','Контакты'));form.append(contacts);
      const channels=el('fieldset',undefined,'lw-channel-filter');channels.append(el('legend','Каналы для сообщений'));
      for(const key of ['telegram','telegram_channel','telegram_bot','whatsapp','vk','vk_community','email'])check(channels,CHANNEL[key],key+'_required');
      field(channels,'Совпадение','message_match',filters.message_match,'text',[['any','Хотя бы один'],['all','Все выбранные']]);form.append(channels);
      const business=el('section',undefined,'mw-business');business.setAttribute('aria-label','Работа с компаниями');const fields=el('div',undefined,'lw-filter-grid');business.append(fields);
      field(fields,'Статус компании','status',filters.status,'text',[['','Все статусы'],...Object.entries(STATUS)]);
      field(fields,'Приоритет','priority',filters.priority,'text',[['','Любой'],['0','Обычный'],['1','Низкий'],['2','Высокий'],['3','Срочный']]);
      field(fields,'Ответ в диалоге','reply_state',filters.reply_state,'text',[['','Все состояния'],...Object.entries(REPLY)]);
      form.append(business);
      const niches=el('section',undefined,'lw-niches');niches.setAttribute('aria-label','Ниши из истории');form.append(niches);
      const sorting=el('div',undefined,'lw-sort');
      field(sorting,'Сортировка','sort_by',filters.sort_by,'text',[['date','Дата поиска'],['name','Название'],['branches','Филиалы'],['rating','Рейтинг'],['contacts','Контакты'],['status','Статус'],['priority','Приоритет'],['last_contact','Последний контакт']]);
      field(sorting,'Направление','sort_dir',filters.sort_dir,'text',[['desc','По убыванию'],['asc','По возрастанию']]);
      sorting.append(button('Сбросить фильтры',()=>{win.clearTimeout(timer);filters={...historyAPI.historyFilterDefaults,queries:[],niches:[],source:filters.source||''};
        for(const input of form.elements){if(!input.name)continue;if(input.type==='checkbox')input.checked=filters[input.name]===true;else input.value=Array.isArray(filters[input.name])?filters[input.name].join('; '):filters[input.name]??'';}
        for(const metric of ['rating','reviews','branches'])for(const bound of ['min','max'])form.elements[metric+'_'+bound].disabled=true;
        if(companySearch)companySearch.value='';syncContactMatch();remember();reload();}));form.append(sorting);
    }else{
    field(form,'Компания, ниша или контакт','q',filters.q);
    field(form,'Дата поиска с','date_from',filters.date_from,'date');
    field(form,'по','date_to',filters.date_to,'date');
    field(form,'Статус компании','status',filters.status,'text',[['','Все статусы'],...Object.entries(STATUS)]);
    field(form,'Приоритет','priority',filters.priority,'text',[['','Любой'],['0','Обычный'],['1','Низкий'],['2','Высокий'],['3','Срочный']]);
    field(form,'Источник','source',filters.source,'text',[['','Все источники'],['yandex','Яндекс Карты'],['google','Google Карты'],['2gis','2ГИС']]);
    const channelBox=el('fieldset',undefined,'lw-channel-filter');channelBox.append(el('legend','Канал связи'));
    for(const channel of ['telegram','telegram_channel','telegram_bot','whatsapp','vk','vk_community','email']) {
      const label=el('label',CHANNEL[channel]),check=el('input');check.type='checkbox';check.name='channels';check.value=channel;
      check.checked=String(filters.channels||'').split(',').includes(channel);label.prepend(check);channelBox.append(label);
    }
    field(channelBox,'Совпадение','channel_mode',filters.channel_mode||'any','text',[['any','Хотя бы один'],['all','Все выбранные']]);form.append(channelBox);
    const advanced=el('details',undefined,'lw-advanced');advanced.append(el('summary','Дополнительные фильтры'));
    const advancedFields=el('div',undefined,'lw-filter-grid');advanced.append(advancedFields);
    for(const [name,label]of Object.entries({city:'Город',niche:'Ниша',account:'Аккаунт диалога',job_id:'ID поиска'}))field(advancedFields,label,name,filters[name]);
    field(advancedFields,'Ответ в диалоге','reply_state',filters.reply_state,'text',[['','Все состояния'],...Object.entries(REPLY)]);
    for(const [metric,label]of [['rating','Рейтинг'],['reviews','Отзывы'],['branches','Филиалы']])for(const [bound,text]of [['min','от'],['max','до']]) {
      const input=field(advancedFields,label+' '+text,metric+'_'+bound,filters[metric+'_'+bound],'number');input.min='0';input.step=metric==='rating'?'0.1':'1';
    }
    for(const [name,label]of [['without_site','Без сайта'],['phone_required','Есть телефон']]) {
      const l=el('label',label),c=el('input');c.type='checkbox';c.name=name;c.checked=filters[name]==='true';l.prepend(c);advancedFields.append(l);
    }
    form.append(advanced);
    const sorting=el('div',undefined,'lw-sort');
    field(sorting,'Сортировка','sort',filters.sort||'search_date','text',[['search_date','Дата поиска'],['name','Название'],['status','Статус'],['priority','Приоритет'],['last_contact','Последний контакт']]);
    field(sorting,'Направление','direction',filters.direction||'desc','text',[['desc','По убыванию'],['asc','По возрастанию']]);
    sorting.append(button('Сбросить фильтры',()=>{filters={};for(const input of form.elements){if(input.type==='checkbox')input.checked=false;else if(input.name)input.value='';}form.elements.sort.value='search_date';form.elements.direction.value='desc';form.elements.channel_mode.value='any';remember();reload();}));
    form.append(sorting);
    }
    const syncContactMatch=()=>{if(historyAPI&&form.elements.message_match)form.elements.message_match.disabled=!['telegram','telegram_channel','telegram_bot','whatsapp','vk','vk_community','email'].some(k=>form.elements[k+'_required']?.checked);};
    // Use the same service + recipient-type pair in ordinary CRM and history mailings.
    for(const input of form.querySelectorAll('input[type="checkbox"]')){
      const key=input.name==='channels'?input.value:input.name.replace(/_required$/,'');
      contactAPI?.decorateContactFilter(doc,input,key);
    }
    root.append(form);syncContactMatch();
    function changed() {
      if(historyAPI){
        for(const input of form.elements){if(!input.name)continue;const name=input.name;
          filters[name]=input.type==='checkbox'?input.checked:input.type==='number'?(input.value===''?(name.endsWith('_max')?null:NaN):Number(input.value)):name==='queries'?input.value.split(/[;\n]+/).map(v=>v.trim()).filter(Boolean):input.value;
        }
      }else{
      const data=new FormData(form);filters=Object.fromEntries(data.entries());filters.channels=data.getAll('channels').join(',');
      for(const name of ['without_site','phone_required'])filters[name]=form.elements[name].checked?'true':'';
      }
      syncContactMatch();remember();win.clearTimeout(timer);timer=win.setTimeout(()=>reload(),160);
    }
    form.addEventListener('input',changed);form.addEventListener('change',changed);
    const layout=el('div',undefined,'lw-layout'),listPanel=el('section',undefined,'lw-list-panel'),count=el('p','','lw-count'),list=el('div',undefined,'lw-list');
    const tableHead=el('div',undefined,'lw-table-head');
    for(const label of (historyAPI?['Компания / ниша','Рейтинг / отзывы','Филиалы','Контакты','Работа с компанией','Действие']:['Компания / ниша','Статус','Приоритет','Ответ','Дата поиска']))tableHead.append(el('span',label));
    list.setAttribute('aria-label','Компании');listPanel.append(count,tableHead,list);
    if(historyAPI){
      companySearch=field(listPanel,'Поиск по названию','company_name',filters.company_name,'search');
      companySearch.placeholder='Название компании…';companySearch.closest('label').className='mw-company-search';listPanel.prepend(companySearch.closest('label'));
      companySearch.addEventListener('input',()=>{filters.company_name=companySearch.value;remember();renderList();});
    }
    const conversation=el('section',undefined,'lw-conversation'),inspector=el('aside',undefined,'lw-inspector');
    layout.append(listPanel,conversation,inspector);root.append(layout);
    const composeGrid=el('section',undefined,'mw-compose-grid');
    if(historyAPI){
      root.classList.add('mw-operating');
      const cityColumn=el('div',undefined,'mw-filter-city'),originColumn=el('div',undefined,'mw-filter-origin');
      const move=(name,parent)=>{const input=form.elements[name];if(input)parent.append(input.closest('label'));};
      const nicheFilter=el('section',undefined,'mw-niche-filter');nicheFilter.setAttribute('aria-label','Ниши');move('queries',nicheFilter);nicheFilter.append(form.querySelector('.lw-niches'));form.prepend(nicheFilter);
      move('city',cityColumn);move('status',cityColumn);move('priority',cityColumn);cityColumn.append(form.querySelector('.mw-business'));
      for(const name of ['source','date_from','date_to'])move(name,originColumn);
      for(const name of ['site_enabled','phone_required'])move(name,form.querySelector('.mw-contact-filter'));
      originColumn.append(form.querySelector('.lw-sort'));
      cityColumn.prepend(nicheFilter);
      const conditionsColumn=el('section',undefined,'mw-conditions-column'),conditions=form.querySelector(':scope>.lw-filter-grid');conditions.classList.add('mw-conditions-box');
      conditionsColumn.append(el('h3','Условия отбора'),conditions);
      for(const metric of ['rating','reviews','branches'])for(const bound of ['min','max']){
        const input=conditions.querySelector('[name="'+metric+'_'+bound+'"]');input.setAttribute('aria-label',input.closest('label').firstChild.textContent);input.closest('label').firstChild.textContent=bound==='min'?'От':'До';
        if(bound==='max')input.placeholder='Без лимита';
      }
      const contactColumn=el('section',undefined,'mw-contact-column'),contactFields=form.querySelector('.mw-contact-filter');contactFields.querySelector('legend').hidden=true;contactFields.setAttribute('aria-label','Контакты');
      contactColumn.append(el('h3','Контакты'),contactFields,form.querySelector('.lw-channel-filter'));
      const filterHeading=el('header',undefined,'mw-filter-heading');filterHeading.append(el('h2','Фильтры'),originColumn.querySelector('.lw-sort button'));
      const listSorting=originColumn.querySelector('.lw-sort');listSorting.classList.add('mw-list-sorting');form.id='mailing-history-filters';
      for(const input of listSorting.querySelectorAll('select'))input.setAttribute('form',form.id);
      for(const input of originColumn.querySelectorAll('input,select'))input.setAttribute('form',form.id);
      originColumn.setAttribute('aria-label','Источник и дата поиска');
      originColumn.addEventListener('input',changed);originColumn.addEventListener('change',changed);
      listSorting.addEventListener('input',changed);listSorting.addEventListener('change',changed);companySearch.closest('label').after(originColumn,listSorting);
      form.replaceChildren(filterHeading,cityColumn,conditionsColumn,contactColumn);
      const operating=el('div',undefined,'mw-operating-grid'),right=el('div',undefined,'mw-right');
      right.append(form,composeGrid);operating.append(layout,right);root.append(operating);
      composeGrid.setAttribute('aria-label','Подготовка по каналам');
      let mailingAccounts=[];
      async function mailingRequest(path,method='GET',body){
        const controller=new AbortController();requests.add(controller);const timeout=win.setTimeout(()=>controller.abort(),method==='POST'?90000:15000);
        try{const response=await win.fetch('/api/mailings'+path,{method,signal:controller.signal,cache:'no-store',headers:{'Content-Type':'application/json','X-Repustar-Request':'1'},...(body===undefined?{}:{body:JSON.stringify(body)})});let data;try{data=await response.json();}catch(_){throw new Error('API рассылки недоступен ('+response.status+')');}if(!response.ok)throw new Error(data.message||data.reason||'API рассылки недоступен ('+response.status+')');return data;}finally{win.clearTimeout(timeout);requests.delete(controller);}
      }
      const accountLoad=mailingRequest('/accounts').then(data=>{mailingAccounts=data.items||[];return null;}).catch(error=>errorText(error));
      function composeAccounts(){
        const dropdown=el('details',undefined,'mw-account-dropdown');
        const summary=el('summary','Аккаунты');
        const count=el('span',' · Выбрано: 0','lw-muted');
        const list=el('div',undefined,'mw-accounts');
        list.setAttribute('role','group');list.setAttribute('aria-label','Аккаунты');
        const sync=()=>{count.textContent=' · Выбрано: '+list.querySelectorAll('input:checked:not(:disabled)').length;};
        list.addEventListener('change',sync);summary.append(count);dropdown.append(summary,list);
        return {dropdown,list,sync};
      }
      function composeCounter(input,limit){
        const hint=el('small',undefined,'mw-compose-limit');hint.setAttribute('aria-live','polite');
        hint.id='limit-'+input.name;input.setAttribute('aria-describedby',hint.id);input.closest('label').append(hint);
        return ()=>{const left=limit-[...input.value].length;hint.textContent=left<0?String(left):'';hint.setAttribute('aria-label',left<0?'Удалите лишние символы: '+(-left):'Лимит: '+limit+' символов');input.setAttribute('aria-invalid',String(left<0));return left<0;};
      }
      for(const channel of ['telegram','whatsapp','email']){
        const panel=el('section',undefined,'mw-compose');panel.dataset.channel=channel;
        const channelHeading=el('header');channelHeading.append(el('h2',CHANNEL[channel]));panel.append(channelHeading);
        const subject=channel==='email'?field(panel,'Тема письма','compose_email_subject',typeof channelSubjects.email==='string'?channelSubjects.email:''):null;
        if(subject){subject.required=true;subject.placeholder='Укажите тему письма';}
        const text=field(panel,'Текст обращения','compose_'+channel,channelDrafts[channel]||'','textarea');
        const limit=channel==='whatsapp'?2000:4096;
        const overLimit=composeCounter(text,limit);
        function composeError(){
          if(!text.value.trim()||Array.from(text.value).length>limit||/\u0000|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(text.value))return 'Введите текст до '+limit+' символов Unicode без NUL и некорректных символов.';
          if(channel==='whatsapp'&&/[\x00-\x09\x0b-\x1f\x7f]/.test(text.value))return 'WhatsApp: табуляция и управляющие символы запрещены.';
          if(subject&&(!subject.value.trim()||Array.from(subject.value).length>200||Array.from(subject.value).some(c=>[0,10,13].includes(c.codePointAt(0)))))return 'Укажите тему письма до 200 символов без переносов строк.';
          return '';
        }
        const attemptStore='repustar.mailings.attempt.v1.'+channel;
        let attempt=null,sending=false,recovering=false;
        try{attempt=JSON.parse(win.localStorage.getItem(attemptStore)||'null');}catch(_){attempt={status:'unknown'};}
        const blockedAttempt=()=>{try{const savedAttempt=JSON.parse(win.localStorage.getItem(attemptStore)||'null');if(savedAttempt&&!['accepted','skipped'].includes(savedAttempt.status))attempt=savedAttempt;}catch(_){return true;}return attempt&&!['accepted','skipped'].includes(attempt.status);};
        function saveAttempt(value){const encoded=JSON.stringify(value);win.localStorage.setItem(attemptStore,encoded);if(win.localStorage.getItem(attemptStore)!==encoded)throw new Error('Не удалось сохранить ключ попытки. Отправка запрещена.');attempt=value;}
        let templateId=null,actionEpoch=0,templates=[],expanded=false;
        const templateBox=el('details',undefined,'mw-template-box');templateBox.append(el('summary','Шаблоны'));
        const templateName=field(templateBox,'','template_name','');templateName.maxLength=160;templateName.placeholder='Название нового шаблона';templateName.setAttribute('aria-label','Название нового шаблона');
        const message=el('p','','mw-template-notice');message.setAttribute('role','status');
        const catalog=el('div',undefined,'mw-template-catalog');
        function syncStart(){start.disabled=overLimit()||!!composeError()||!checked.size||!accountBox.querySelector('input:checked:not(:disabled)')||sending||recovering||!!blockedAttempt();}
        function invalidate(){++actionEpoch;syncStart();if(!attempt&&!sending)result.textContent='';}
        function renderTemplates(){
          catalog.replaceChildren();templates.sort((a,b)=>String(b.last_used_at||'').localeCompare(String(a.last_used_at||''))||String(a.name).localeCompare(String(b.name),'ru'));
          for(const item of (expanded?templates:templates.slice(0,3))){const choose=button(item.name,async()=>{
            choose.disabled=true;try{const used=await mailingRequest('/templates/'+encodeURIComponent(item.id)+'/use','POST',{});if(disposed)return;Object.assign(item,used);text.value=item.text;channelDrafts[channel]=text.value;if(subject){subject.value=item.subject||'';channelSubjects.email=subject.value;}templateId=item.id;persistMailing();invalidate();renderTemplates();message.textContent='';}catch(e){message.textContent=errorText(e);}finally{choose.disabled=false;}
          });choose.dataset.templateId=item.id;choose.setAttribute('aria-pressed',String(templateId===item.id));
            const row=el('div',undefined,'mw-template-row');
            const remove=button('×',async()=>{
              if(!win.confirm('Удалить шаблон «'+item.name+'»? Текст обращения и черновики компаний останутся.'))return;
              remove.disabled=true;choose.disabled=true;
              try{await mailingRequest('/templates/'+encodeURIComponent(item.id)+'/delete','POST',{});if(disposed)return;templates=templates.filter(t=>t.id!==item.id);if(templateId===item.id)templateId=null;invalidate();renderTemplates();message.textContent='';}
              catch(e){message.textContent=errorText(e);}finally{remove.disabled=false;choose.disabled=false;}
            },'mw-template-remove');remove.setAttribute('aria-label','Удалить шаблон '+item.name);row.append(choose,remove);catalog.append(row);}

          if(templates.length>3){const toggle=button(expanded?'Свернуть':'Все шаблоны ('+templates.length+')',()=>{expanded=!expanded;renderTemplates();});toggle.dataset.action='toggle-templates';toggle.setAttribute('aria-expanded',String(expanded));catalog.append(toggle);}
        }
        const saveTemplate=button('Сохранить новый',async()=>{
          if(composeError()){message.textContent=composeError();return;}
          if(subject&&!subject.value.trim()){message.textContent='Укажите тему письма';subject.focus();return;}
          if(!templateName.value.trim()||!text.value.trim()){message.textContent='Укажите название и текст шаблона';return;}
          saveTemplate.disabled=true;try{const item=await mailingRequest('/templates','POST',{channel,name:templateName.value.trim(),text:text.value,...(subject?{subject:subject.value}:{})});if(disposed)return;templates.push(item);templateName.value='';renderTemplates();message.textContent='';}catch(e){message.textContent=errorText(e);}finally{saveTemplate.disabled=false;}
        });saveTemplate.dataset.action='save-template';templateBox.append(saveTemplate,catalog,message);
        const offerBox=el('details',undefined,'mw-template-box');offerBox.append(el('summary','Персональный шаблон (слоты)'));
        const offerSelect=el('select');offerSelect.setAttribute('aria-label','Шаблон со слотами');offerBox.append(offerSelect);
        const offerApply=button('Применить к выбранной точке',async()=>{
          const ref=checked.size?[...checked.values()][0]:null;
          if(!ref){message.textContent='Выбери точку в списке выше — шаблон подставит её данные.';return;}
          if(!offerSelect.value){message.textContent='Выбери шаблон из списка';return;}
          if(checked.size>1)message.textContent='Точек выбрано несколько: применяю к первой выбранной.';
          offerApply.disabled=true;
          try{const res=await mailingRequest('/apply-template','POST',{template_id:offerSelect.value,job_id:ref.job_id,key:ref.key});if(disposed)return;text.value=res.text;channelDrafts[channel]=text.value;templateId=null;persistMailing();invalidate();message.textContent='Слоты подставлены для «'+(res.name||'точки')+'». Проверь текст и отправляй.';}
          catch(e){message.textContent=errorText(e);}finally{offerApply.disabled=false;}
        });offerBox.append(offerSelect,offerApply);
        fetch('/api/mailings/settings',{headers:{'X-Repustar-Request':'1'}}).then(r=>r.json()).then(s=>{
          offerSelect.replaceChildren();for(const t of (s.templates||[])){const o=el('option',t.title||'Шаблон');o.value=t.id;offerSelect.append(o);}
          if(!offerSelect.children.length){const o=el('option','Нет шаблонов');o.value='';offerSelect.append(o);offerApply.disabled=true;}
        }).catch(()=>{offerBox.append(el('p','Не удалось загрузить шаблоны','lw-muted'));});
        panel.append(offerBox);
        const {dropdown:accountDropdown,list:accountBox,sync:syncAccountCount}=composeAccounts();
        const accountNotice=el('p','Загрузка аккаунтов…','mw-account-notice lw-muted');accountBox.append(accountNotice);panel.append(accountDropdown);
        accountLoad.then(error=>{if(disposed)return;accountNotice.textContent=error||'';const items=mailingAccounts.filter(a=>a.provider===channel);if(!items.length&&!error)accountNotice.textContent='Для канала нет сохранённых аккаунтов';for(const a of items){const label=el('label'),input=el('input');input.type='checkbox';input.dataset.accountId=a.id;input.checked=(channelAccounts[channel]||[]).includes(a.id);input.disabled=!a.connected&&!a.test_outbound_ready;label.append(input,el('span',a.label+' · '+(a.test_outbound_ready?'только РепуСтар — тест':!a.connected?'не подключён':a.outbound_allowed?'отправка доступна':'отправка отключена')));input.addEventListener('change',()=>{channelAccounts[channel]=[...accountBox.querySelectorAll('input:checked:not(:disabled)')].map(n=>n.dataset.accountId);persistMailing();invalidate();});accountBox.append(label);}syncAccountCount();syncStart();});
        const payload=()=>({channel,selection:[...checked.values()],account_ids:[...accountBox.querySelectorAll('input:checked:not(:disabled)')].map(n=>n.dataset.accountId),text:text.value,...(subject?{subject:subject.value}:{}),...(templateId?{template_id:templateId}:{})});
        const result=el('p','','mw-preview');result.setAttribute('role','status');
        function showAttempt(data){
          const evidence=data.items?.find(i=>i.evidence)?.evidence;
          const statuses={accepted:'Принято провайдером',pending:'Ожидает результата',unknown:'Исход не подтверждён',not_found:'Пока не найдена',skipped:'Пропущена'};
          const stages={preflight:'Проверка перед отправкой',provider_dispatch:'Передача исполнителю',provider_send:'Отправка провайдеру',provider_receipt:'Подтверждение провайдера',receipt_storage:'Сохранение подтверждения'};
          result.textContent='Попытка: '+(statuses[data.status]||'Исход не подтверждён')+' · '+(data.reason||'Исход не подтверждён. Не повторяйте отправку.')+(evidence?' · Этап: '+(stages[evidence.stage]||'Уточняется')+' · Вызов отправки: '+(evidence.send_invoked===true?'выполнен':evidence.send_invoked===false?'не выполнялся':'не подтверждён'):'');
        }
        async function recoverAttempt(){
          if(recovering||!attempt?.key)return;
          recovering=true;syncStart();
          try{const data=await mailingRequest('/attempt?key='+encodeURIComponent(attempt.key));if(disposed)return;saveAttempt({...attempt,status:data.status});showAttempt(data);}
          catch(_){result.textContent='Статус попытки недоступен. Ключ сохранён; отправка не повторяется. Проверьте статус позже.';}
          finally{recovering=false;if(!disposed)syncStart();}
        }
        const start=button('Начать рассылку',async()=>{
          if(start.disabled||sending||blockedAttempt())return;
          const body=payload(),token=actionEpoch;let committed=false;
          sending=true;syncStart();result.textContent='Подготовка отправки…';
          try{
            const data=await mailingRequest('/preview','POST',body);
            if(disposed||token!==actionEpoch||JSON.stringify(body)!==JSON.stringify(payload())){if(!disposed)result.textContent='Параметры изменились. Нажмите «Начать рассылку» ещё раз.';return;}
            if(!data.outbound_allowed||!data.counts?.eligible){result.textContent=data.reason||'Нет доступных получателей.';return;}
            if(!win.confirm('Начать рассылку через '+CHANNEL[channel]+'? Получателей: '+data.counts.eligible+(data.counts.skipped?' · Пропущено: '+data.counts.skipped:''))){result.textContent='Отправка отменена.';return;}
            if(blockedAttempt())return;
            // Persist and read back BEFORE POST. Never resend this key on recovery.
            saveAttempt({key:win.crypto.randomUUID(),status:'pending'});
            committed=true;
            const outcome=await mailingRequest('/campaigns','POST',{...body,idempotency_key:attempt.key});
            saveAttempt({...attempt,status:outcome.status});if(!disposed)showAttempt(outcome);
          }catch(e){if(!disposed)result.textContent=committed?'Отправка не подтверждена. Автоповтора нет.':errorText(e);if(committed&&!disposed)await recoverAttempt();}
          finally{sending=false;if(!disposed)syncStart();}
        },'primary');start.disabled=true;start.dataset.action='start';
        text.addEventListener('input',()=>{channelDrafts[channel]=text.value;templateId=null;persistMailing();invalidate();});
        if(subject)subject.addEventListener('input',()=>{channelSubjects.email=subject.value;templateId=null;persistMailing();invalidate();});
        root.addEventListener('mailing-selection-change',invalidate);
        panel.append(start,result,templateBox);composeGrid.append(panel);syncStart();
        panel.addEventListener('mailing-channel-open',()=>{if(blockedAttempt())recoverAttempt();});
        if(attempt){showAttempt(attempt);if(attempt.key)recoverAttempt();}
        mailingRequest('/templates?channel='+channel).then(data=>{if(!disposed){templates=data.items||[];renderTemplates();}}).catch(e=>{message.textContent=errorText(e);});
      }
      const vkPanel=el('section',undefined,'mw-compose');vkPanel.dataset.channel='vk';
      const vkHeader=el('header');vkHeader.append(el('h2','VK'));vkPanel.append(vkHeader);
      const vkDraft=field(vkPanel,'Текст обращения','compose_vk',channelDrafts.vk||'','textarea');
      const vkOfferBox=el('details',undefined,'mw-template-box');vkOfferBox.append(el('summary','Персональный шаблон (слоты)'));
      const vkOfferSelect=el('select');vkOfferSelect.setAttribute('aria-label','Шаблон со слотами для VK');vkOfferBox.append(vkOfferSelect);
      const vkOfferApply=button('Применить к выбранной точке',async()=>{
        if(!vkRequest){vkOfferBox.append(el('p','Выбери одну точку с VK в списке выше.','lw-muted'));return;}
        if(!vkOfferSelect.value){vkOfferBox.append(el('p','Выбери шаблон из списка.','lw-muted'));return;}
        vkOfferApply.disabled=true;
        try{const res=await mailingRequest('/apply-template','POST',{template_id:vkOfferSelect.value,job_id:vkRequest.ref.job_id,key:vkRequest.ref.key});if(disposed)return;vkDraft.value=res.text;channelDrafts.vk=vkDraft.value;persistMailing();syncVkButton();vkSendResult.textContent='Слоты подставлены для «'+(res.name||'точки')+'». Проверь текст и подтверждай отправку.';}
        catch(e){vkSendResult.textContent=errorText(e);}finally{vkOfferApply.disabled=false;}
      });vkOfferBox.append(vkOfferSelect,vkOfferApply);
      fetch('/api/mailings/settings',{headers:{'X-Repustar-Request':'1'}}).then(r=>r.json()).then(s=>{
        vkOfferSelect.replaceChildren();for(const t of (s.templates||[])){const o=el('option',t.title||'Шаблон');o.value=t.id;vkOfferSelect.append(o);}
        if(!vkOfferSelect.children.length){const o=el('option','Нет шаблонов');o.value='';vkOfferApply.disabled=true;}
      }).catch(()=>{});
      vkPanel.append(vkOfferBox);
      const vkOverLimit=composeCounter(vkDraft,2000),vkLinks=el('div',undefined,'mw-preview');
      const vkSendResult=el('p',undefined,'mw-preview');vkSendResult.setAttribute('role','status');
      const {dropdown:vkAccountDropdown,list:vkAccounts,sync:syncVkAccountCount}=composeAccounts();
      const vkAccountNotice=el('p','Загрузка аккаунтов…','mw-account-notice lw-muted');vkAccounts.append(vkAccountNotice);
      let vkAccount='';
      let vkSendBusy=false,vkRequest=null;
      const vkAttemptKey='repustar.mailings.vk-last-attempt.v1';
      const vkSendLabels={accepted:'VK принял сообщение: оно осталось в чате после перезагрузки.',pending:'Попытка выполняется. Не отправляйте повторно.',unknown:'VK не подтвердил приём. Повтор для получателя заблокирован.',not_sent:'До нажатия «Отправить» дело не дошло. Проверьте вход и доступность ЛС.',missing:'Запись попытки не найдена.'};
      async function recoverVK(){
        try{const id=win.localStorage.getItem(vkAttemptKey);if(!id)return;const r=await mailingRequest('/vk-send/attempt/'+encodeURIComponent(id));if(!disposed&&win.localStorage.getItem(vkAttemptKey)===id)vkSendResult.textContent=vkSendLabels[r.status]||'Статус недоступен.';}
        catch(e){if(!disposed)vkSendResult.textContent=errorText(e);}
      }
      const vkSend=button('Начать рассылку',async()=>{
        if(disposed||vkSend.disabled||vkSendBusy||!vkRequest)return;
        const {ref,endpoint,company}=vkRequest,text=vkDraft.value,account=vkAccount;
        if(!win.confirm('Отправить одно сообщение VK компании «'+company+'»?\n'+endpoint+'\n\n'+text))return;
        let action;
        try{action=win.crypto.randomUUID().replace(/-/g,'');win.localStorage.setItem(vkAttemptKey,action);if(win.localStorage.getItem(vkAttemptKey)!==action)throw Error();}
        catch(_){vkSendResult.textContent='Не удалось сохранить номер попытки. Ничего не отправлено.';return;}
        vkSendBusy=true;syncVkButton();vkSendResult.textContent='Отправка VK…';
        try{const r=await mailingRequest('/vk-send','POST',{action,selection:ref,endpoint,account_id:account,text,confirmed:true});if(!disposed)vkSendResult.textContent=vkSendLabels[r.status]||'Статус недоступен.';}
        catch(e){if(!disposed){vkSendResult.textContent=errorText(e);if(e.name==='AbortError'||e instanceof TypeError)await recoverVK();}}
        finally{vkSendBusy=false;if(!disposed)syncVkButton();}
      },'primary');
      vkSend.dataset.action='start';
      function syncVkButton(){vkSend.disabled=vkOverLimit()||vkSendBusy||!vkRequest||!vkAccount||!vkDraft.value.trim()||/[\x00-\x09\x0b-\x1f\x7f\uD800-\uDFFF]/u.test(vkDraft.value);}
      mailingRequest('/vk-send/accounts').then(data=>{
        if(disposed)return;const items=data.items||[],saved=channelAccounts.vk?.[0];
        vkAccount=items.some(a=>a.id===saved)?saved:channelAccounts.vk?.length!==0&&items.length===1?items[0].id:'';
        vkAccountNotice.textContent=items.length?'':'Для канала нет сохранённых аккаунтов';
        for(const a of items){
          const label=el('label'),input=el('input');input.type='checkbox';input.checked=a.id===vkAccount;label.append(input,el('span',a.label));
          input.addEventListener('change',()=>{
            if(input.checked)for(const other of vkAccounts.querySelectorAll('input:checked'))if(other!==input)other.checked=false;
            vkAccount=input.checked?a.id:'';channelAccounts.vk=vkAccount?[vkAccount]:[];persistMailing();syncVkButton();
          });vkAccounts.append(label);
        }
        syncVkAccountCount();syncVkButton();
      }).catch(e=>{if(!disposed)vkAccountNotice.textContent=errorText(e);});
      vkDraft.addEventListener('input',()=>{channelDrafts.vk=vkDraft.value;persistMailing();syncVkButton();});
      function renderVKRecipients(){
        vkRequest=null;syncVkButton();vkLinks.replaceChildren();
        const ref=checked.size===1?[...checked.values()][0]:null;
        if(!ref)return;
        const entry=visibleEntries.find(e=>e.jobId===ref.job_id&&e.row.key===ref.key);
        if(!entry)return;
        loadCatalogChannels(false);
        const lead=leadFor(entry);
        const cat=win.__rwCatalogChannels;
        const catalog=cat?cat.get((entry.row.source||'')+'|'+(entry.row.key||'').split('#')[0]):null;
        const endpoints=new Map();
        // Прямой сбор VK-ссылок: typedContacts отбрасывает профили с неподтверждённым типом,
        // а каталог-правки и снапшот уже содержат готовые адресаты.
        const addVkEndpoints=list=>{for(const raw of Array.isArray(list)?list:[]){const m=typeof raw==='string'?raw.match(/^https:\/\/(?:www\.|m\.)?vk\.(?:ru|com)\/([A-Za-z0-9][A-Za-z0-9_.-]{0,99})\/?$/i):null;if(!m)continue;const slug=m[1].toLowerCase();if(/^(?:wall|photo|video|topic|gim|write|app|clip|album|product)-?\d/i.test(slug))continue;if(['feed','im','login','away.php','join','search','settings','groups','friends','restore','support','market','services','help','clips','video','apps','photos','audios','cdek.shopping','upsetttttt'].includes(slug))continue;endpoints.set('/'+slug,raw);}};
        if(catalog){addVkEndpoints(catalog.vk);addVkEndpoints(catalog.vk_community);}
        else{const typed=historyAPI.typedContacts(lead||entry.row);addVkEndpoints(typed.vk);addVkEndpoints(typed.vk_community);}
        if(endpoints.size===1&&lead&&!['blocked','declined','refused'].includes(lead.status))vkRequest={ref,endpoint:[...endpoints.values()][0],company:entry.row.name||'Выбранная компания'};
        else if(endpoints.size===1&&!lead)vkLinks.append(el('p','Откройте карточку кнопкой «Написать», чтобы сохранить компанию в лидах, затем вернитесь в рассылку.'));
        syncVkButton();
        if(!endpoints.size){(window.__catDbg=window.__catDbg||[]).push('miss: cat='+(catalog?'yes':'null')+' typedVK='+JSON.stringify(typed.vk)+' typedVC='+JSON.stringify(typed.vk_community)+' hasLead='+!!lead);vkLinks.textContent='Нет подтверждённого контакта VK для отправки.';}
        else if(endpoints.size>1)vkLinks.textContent='У компании несколько контактов VK. Получатель неоднозначен.';
        else if(lead&&!vkRequest)vkLinks.textContent='Для этой компании отправка запрещена.';
        (window.__catDbg=window.__catDbg||[]).push('end endp='+endpoints.size+' vkReq='+(vkRequest?'set':'null')+' lead='+(lead?lead.status:'none'));
      }
      root.addEventListener('mailing-vk-selection-render',renderVKRecipients);
      root.addEventListener('mailing-selection-change',renderVKRecipients);
      vkPanel.append(vkAccountDropdown,vkSend,vkSendResult,vkLinks);composeGrid.append(vkPanel);
      vkPanel.addEventListener('mailing-channel-open',()=>{if(!vkSendBusy)recoverVK();});
      renderVKRecipients();
      const channelTabs=el('div',undefined,'mw-channel-tabs');
      channelTabs.setAttribute('role','tablist');channelTabs.setAttribute('aria-label','Канал рассылки');
      const panels=[...composeGrid.children],tabs=[];
      function showChannel(index,focus=false){
        panels.forEach((panel,i)=>{panel.hidden=i!==index;tabs[i].setAttribute('aria-selected',String(i===index));tabs[i].tabIndex=i===index?0:-1;});
        panels[index].dispatchEvent(new win.Event('mailing-channel-open'));
        if(focus)tabs[index].focus();
      }
      panels.forEach((panel,i)=>{
        const channel=panel.dataset.channel,tab=button(CHANNEL[channel],()=>showChannel(i));
        tab.id='mailings-tab-'+channel;panel.id='mailings-panel-'+channel;
        tab.setAttribute('role','tab');tab.setAttribute('aria-controls',panel.id);
        panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',tab.id);
        tab.addEventListener('keydown',event=>{
          const next={ArrowLeft:(i+panels.length-1)%panels.length,ArrowRight:(i+1)%panels.length,Home:0,End:panels.length-1}[event.key];
          if(typeof next==='number'){event.preventDefault();showChannel(next,true);}
        });
        tabs.push(tab);channelTabs.append(tab);
      });
      composeGrid.prepend(channelTabs);showChannel(0);
    }

    function focusMode(active){if(historyAPI)composeGrid.hidden=active;root.classList.toggle('lw-focused',active);form.hidden=active;top.hidden=active;legacy.hidden=active;root.classList.remove('lw-details-open');}
    function showEmpty() {conversation.replaceChildren();inspector.replaceChildren();layout.classList.remove('lw-selected');focusMode(false);}
    function leadFor(entry){
      const source=entry.row.source|| (entry.row.key.startsWith('google:')?'google':entry.row.key.startsWith('2gis:')?'2gis':'yandex');
      return rows.find(row=>row.provider===source&&(row.point_key===entry.row.key||entry.row.key.startsWith(row.point_key+'#')||(entry.row.org_id!=null&&String(row.facts.org_id)===String(entry.row.org_id))));
    }
    async function writePoint(entry,control){
      control.disabled=true;const token=++epoch;
      try{
        let lead=leadFor(entry);
        if(!lead||!lead.occurrences.some(o=>o.job_id===entry.jobId)){
          const imported=await request('/import','POST',{job_id:entry.jobId,keys:[entry.row.key]});
          if(disposed||token!==epoch)return;
          const id=imported.lead_ids?.[0];if(!id)throw new Error('Не удалось открыть локальную карточку');
          lead=await request('/leads/'+encodeURIComponent(id));if(disposed||token!==epoch)return;
          rows=rows.filter(row=>row.id!==id);rows.push(lead);
        }
        await open(lead.id,true,entry.jobId);
      }catch(e){if(!disposed&&token===epoch)notice.textContent=errorText(e);}finally{control.disabled=false;}
    }
    function matchesMailingEntry(entry){
      const lead=leadFor(entry),normalize=value=>String(value||'').toLocaleLowerCase('ru').replaceAll('ё','е');
      return normalize(entry.row.name).includes(normalize(filters.company_name).trim())&&(!filters.status||(lead?.status||'new')===filters.status)&&(!filters.priority||String(lead?.priority||0)===filters.priority)&&(!filters.reply_state||(lead?.reply?.state||'not_checked')===filters.reply_state)&&(!filters.account||lead?.accounts?.includes(filters.account));
    }
    function renderList() {
      count.textContent='Компаний: '+rows.length;list.replaceChildren();
      if(historyAPI){
        // Manual own test records share normal selection UI, retaining honest provenance.
        const manualEntries=rows.filter(row=>row.provider==='manual'&&row.facts?.is_test===true).flatMap(row=>(row.occurrences||[]).map(occ=>({
          row:{...occ.facts,key:occ.facts.key||row.point_key,source:'manual',site:occ.facts.website||occ.facts.site},
          jobId:occ.job_id||('manual:'+row.id),
          foundAt:occ.search_date,settings:{},isManualTest:true
        })));
        const entries=[...manualEntries,...historyEntries].filter(matchesMailingEntry);
        historyNicheCatalog=historyAPI.historyNicheCounts(historyCatalogEntries.filter(matchesMailingEntry),filters);
        if(['status','priority','last_contact'].includes(filters.sort_by)){
          const key=filters.sort_by,direction=filters.sort_dir==='asc'?1:-1,value=e=>{const lead=leadFor(e);return key==='last_contact'?(lead?.last_contact||null):key==='priority'?(lead?.priority||0):(lead?.status||'new');};
          entries.sort((a,b)=>{const av=value(a),bv=value(b);if(av===null)return bv===null?0:1;if(bv===null)return -1;return direction*(typeof av==='number'?av-bv:String(av).localeCompare(String(bv),'ru'));});
        }
        visibleEntries=entries;
        loadCatalogChannels(false);
        const visibleKeys=new Set(entries.map(e=>e.row.key));let selectionPruned=false;
        for(const key of checked.keys())if(!visibleKeys.has(key)){checked.delete(key);selectionPruned=true;}
        if(selectionPruned){persistMailing();root.dispatchEvent(new win.Event('mailing-selection-change'));}
        count.textContent='Компаний: '+entries.length;updateSelectionCount();
        const niches=form.querySelector('.lw-niches');niches.replaceChildren();
        const shownNiches=nicheCatalogOpen?historyNicheCatalog:historyNicheCatalog.slice(0,8),nicheItems=el('div',undefined,'lw-niche-items');
        for(const {query,count:total}of shownNiches){const active=(filters.niches||[]).includes(query),chip=button('',()=>{filters.niches=active?filters.niches.filter(v=>v!==query):[...(filters.niches||[]),query];remember();reload();},'history-niche');chip.append(el('span',query,'mw-niche-name'),el('span',String(total),'mw-niche-count'));chip.dataset.niche=query;chip.setAttribute('aria-pressed',String(active));nicheItems.append(chip);}
        for(const query of filters.niches||[])if(!shownNiches.some(item=>item.query===query)){const chip=button('',()=>{filters.niches=filters.niches.filter(v=>v!==query);remember();reload();},'history-niche');chip.append(el('span',query,'mw-niche-name'),el('span',String(historyNicheCatalog.find(item=>item.query===query)?.count||0),'mw-niche-count'));chip.dataset.niche=query;chip.setAttribute('aria-label','Убрать нишу: '+query);chip.setAttribute('aria-pressed','true');nicheItems.append(chip);}
        niches.classList.toggle('is-open',nicheCatalogOpen);niches.append(nicheItems);
        if(historyNicheCatalog.length>8){const toggle=button(nicheCatalogOpen?'Свернуть':'Развернуть',()=>{nicheCatalogOpen=!nicheCatalogOpen;renderList();});toggle.dataset.action='toggle-niches';toggle.setAttribute('aria-expanded',String(nicheCatalogOpen));niches.append(toggle);}
        for(const entry of entries){
          const r=entry.row,lead=leadFor(entry),item=el('div',undefined,'lw-row');item.dataset.pointKey=r.key;item.dataset.jobId=entry.jobId;
          if(lead)item.dataset.id=lead.id;
          if(entry.isManualTest&&lead)item.dataset.testCompany=lead.id;
          const company=el('div',undefined,'lw-company');company.append(el('strong',r.name||'Без названия'),el('span',historyAPI.historyNiches(entry).join(' · '),'lw-row-meta'),el('small',r.address||''),el('small',localDate(entry.foundAt),'history-origin'));
          const links=el('div',undefined,'company-links');if(historyAPI.safeUrl(r.maps_url))links.append(safeLink(SOURCE[r.source]||'Карты',r.maps_url));if(historyAPI.safeUrl(r.site))links.append(safeLink('Сайт',r.site));company.append(links);
          const rating=el('div',undefined,'lw-rating');rating.append(el('strong',historyAPI.ratingLabel(r.rating)),el('small','Отзывов: '+(r.rating===0&&r.reviews===0?'не проверено':r.reviews??'—')));
          const branches=el('div',undefined,'lw-branches');branches.append(el('strong',historyAPI.branchCountLabel(r)));if(r.city)branches.append(el('small',r.branch_scope==='moscow_region'?'Москва и МО':r.city));
          const contacts=el('div',undefined,'lw-contacts');
          const cat=win.__rwCatalogChannels;
          const catalogRow=cat?cat.get((r.source||'')+'|'+(r.key||'').split('#')[0]):null;
          contactItems(contacts,catalogRow?{...r,vk:catalogRow.vk,vk_community:catalogRow.vk_community}:(lead||r));
          if(!contacts.childElementCount)contacts.append(el('small','Контакты не найдены'));
          const business=el('div',undefined,'lw-row-business');business.append(el('span',STATUS[lead?.status||'new']),el('small','Приоритет: '+['Обычный','Низкий','Высокий','Срочный'][lead?.priority||0]),el('small',replyLabel(lead?.reply)));
          if(r.contact_name||r.username)company.append(el('small',r.contact_name||r.username));
          if(lead?.last_contact)business.append(el('small','Последний контакт: '+localDate(lead.last_contact)));
          if(lead?.accounts?.length)business.append(el('small','Аккаунты диалога: '+lead.accounts.map(accountLabel).join(' · ')));
          const openCard=()=>openPoint(entry,true);
          const write=button('Открыть компанию',openCard,'mw-open');
          const checkLabel=el('label',undefined,'mw-card-select'),check=el('input');check.type='checkbox';check.className='mw-select';check.setAttribute('aria-label','Выбрать '+(r.name||'компанию'));check.checked=checked.has(r.key);checkLabel.append(check,el('span','В рассылку'));
          check.addEventListener('change',()=>{if(check.checked)checked.set(r.key,{job_id:entry.jobId,key:r.key});else checked.delete(r.key);persistMailing();root.dispatchEvent(new win.Event('mailing-selection-change'));updateSelectionCount();});
          item.tabIndex=0;item.setAttribute('role','group');item.setAttribute('aria-label',r.name||'Компания');
          item.addEventListener('click',event=>{if(event.target.closest('a,button,label,input'))return;openCard();});item.addEventListener('keydown',event=>{if(event.target===item&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openCard();}});
          company.append(el('small',entry.isManualTest?'Тест · Собственные контакты · Добавлено вручную':(SOURCE[r.source]||SOURCE[lead?.provider]||'Яндекс Карты')+' · Поиск '+entry.jobId.slice(0,8),'history-origin'));
          item.append(checkLabel,company,rating,branches,contacts,business,write);list.append(item);
        }
        if(!entries.length)list.append(el('p','Нет компаний по выбранным условиям. Измените фильтры.','lw-empty'));
        return;
      }
      for(const row of rows){
        const b=button('',()=>open(row.id,true),'lw-row');b.dataset.id=row.id;b.setAttribute('aria-pressed',String(selected===row.id));
        const company=el('span',undefined,'lw-company');company.append(el('strong',row.facts.name||'Без названия'),el('span',[categories(row.facts),row.facts.city||row.facts.address].filter(Boolean).join(' · '),'lw-row-meta'));
        const contacts=el('div',undefined,'lw-contacts');contactItems(contacts,row.facts,row.channels);company.append(contacts);
        b.append(company,el('span',STATUS[row.status],'lw-row-status'),el('span',['Обычный','Низкий','Высокий','Срочный'][row.priority],'lw-row-priority'),el('span',replyLabel(row.reply),'lw-row-state'),el('small',localDate(row.search_date),'lw-row-date'));
        list.append(b);
      }
      if(!rows.length)list.append(el('p','Нет компаний по выбранным условиям. Добавьте выбранные результаты поиска или измените фильтры.','lw-empty'));
    }
    function updateSelectionCount(){
      root.dispatchEvent(new win.Event('mailing-vk-selection-render'));
      count.dataset.selected=String(checked.size);const old=listPanel.querySelector('.mw-selection-count');if(old)old.remove();
      if(historyAPI){
        const toolbar=el('div',undefined,'mw-selection-count'),all=visibleEntries.length>0&&visibleEntries.every(e=>checked.has(e.row.key));
        const selectAll=button(all?'Снять выбор':'Выбрать все',()=>{
          if(all)for(const entry of visibleEntries)checked.delete(entry.row.key);
          else for(const entry of visibleEntries)checked.set(entry.row.key,{job_id:entry.jobId,key:entry.row.key});
          persistMailing();root.dispatchEvent(new win.Event('mailing-selection-change'));renderList();
        });selectAll.dataset.action='select-all-companies';selectAll.disabled=!visibleEntries.length;selectAll.setAttribute('aria-pressed',String(all));
        toolbar.append(selectAll,el('span','Выбрано: '+checked.size));listPanel.insertBefore(toolbar,list);
      }
    }
    async function openPoint(entry,push){
      const lead=leadFor(entry);if(lead)return open(lead.id,push,entry.jobId);
      stopRefresh();activeThread=null;++epoch;selected='history:'+entry.row.key;selectedJob=entry.jobId;remember();
      if(push)win.history.pushState({...win.history.state,lwLead:selected,lwJob:selectedJob},'',win.location.href);
      const r=entry.row;detail={id:null,provider:r.source||'yandex',facts:r,status:'new',priority:0,notes:'',draft:'',threads:[],channels:Object.fromEntries(['telegram','whatsapp','vk','email','phone'].map(c=>[c,r[c==='email'?'emails':c==='phone'?'phones':c]||[]])),occurrences:[{job_id:entry.jobId,search_date:entry.foundAt,settings:{query:entry.query,city:entry.city}}],search_date:entry.foundAt,bind_available:false,sync_available:false};
      layout.classList.add('lw-selected');focusMode(true);renderDetail();
      conversation.prepend(el('p','Результат истории · карточка CRM ещё не создана. Просмотр не импортирует компанию.','lw-muted'));
      for(const input of inspector.querySelectorAll('input,select,textarea,button'))input.disabled=true;
      inspector.querySelector('.primary').hidden=true;conversation.querySelector('[name=draft]').disabled=true;
    }
    async function reload() {
      const token=++listEpoch;count.textContent='Загрузка…';
      try {const data=await request('/leads?'+(historyAPI?'':new URLSearchParams({...filters,utc_offset_minutes:-new Date().getTimezoneOffset()})));if(disposed||token!==listEpoch)return;
        if(historyAPI){
          const controller=new AbortController();requests.add(controller);
          try {const response=await win.fetch('/api/jobs',{signal:controller.signal,cache:'no-store'});if(!response.ok)throw new Error('Не удалось загрузить историю поисков');const jobs=await response.json();if(disposed||token!==listEpoch)return;
            if(!Array.isArray(jobs))throw new Error('Некорректная история поисков');
            const kind={yandex:'maps',google:'google_maps','2gis':'dgis'}[filters.source];
            const scoped=kind?jobs.filter(job=>(job.kind||'maps')===kind):jobs;
            const all=historyAPI.historyCompanies(scoped,filters);historyCatalogEntries=all;
            historyEntries=historyAPI.sortHistory(all.filter(e=>historyAPI.historyMatches(e,filters)),filters);
          }
          finally {requests.delete(controller);}
        }
        rows=data.items;renderList();if(historyAPI&&selected?.startsWith('history:')){const entry=historyEntries.find(e=>e.row.key===selected.slice(8)&&e.jobId===selectedJob);if(entry)await openPoint(entry,false);else{selected=null;remember();showEmpty();}}else if(selected&&rows.some(r=>r.id===selected))await open(selected,false);else{stopRefresh();activeThread=null;++epoch;selected=null;detail=null;remember();showEmpty();}
      }catch(e){if(!disposed&&token===listEpoch){count.textContent='Список недоступен';notice.textContent=errorText(e);}}
    }
    function close() {
      stopRefresh();activeThread=null;const previous=selected;++epoch;selected=null;selectedJob=null;detail=null;win.history.replaceState({...win.history.state,lwLead:null,lwJob:null},'',win.location.href);remember();showEmpty();renderList();
      [...list.children].find(n=>n.dataset.id===previous||n.dataset.pointKey===previous?.slice(8))?.focus();
    }
    async function open(id,push,jobId=selected===id?selectedJob:null) {
      stopRefresh();if(selected!==id)activeThread=null;const token=++epoch;selected=id;selectedJob=jobId;remember();renderList();
      if(push)win.history.pushState({...win.history.state,lwLead:id,lwJob:jobId},'',win.location.href);
      layout.classList.add('lw-selected');focusMode(true);conversation.replaceChildren(el('p','Загрузка карточки…'));inspector.replaceChildren();
      try {const data=await request('/leads/'+encodeURIComponent(id));if(disposed||token!==epoch)return;
        if(historyAPI&&jobId){
          // Use the repository's authoritative occurrence projection, never normalized history rows.
          const scoped=await request('/leads?'+new URLSearchParams({job_id:jobId}));if(disposed||token!==epoch)return;
          const match=scoped.items.find(row=>row.id===id);
          if(!match)throw new Error('Выбранный результат поиска не сохранён в карточке');
          Object.assign(data,{facts:match.facts,search_date:match.search_date,channels:match.channels});
        }
        detail=data;renderDetail();}
      catch(e){if(!disposed&&token===epoch)conversation.replaceChildren(el('p',errorText(e)),button('К списку',close));}
    }
    function renderDetail() {
      const data=detail;conversation.replaceChildren();inspector.replaceChildren();
      const bar=el('div',undefined,'lw-dialog-heading');bar.append(button('К списку',close),el('h2',data.facts.name||'Без названия'),button('О компании',()=>root.classList.toggle('lw-details-open'),'lw-details-toggle'));conversation.append(bar);
      const token=epoch;
      let provider=data.threads.find(t=>t.id===activeThread)?.provider || data.threads[0]?.provider || 'telegram', failures=0;
      const channelBar=el('div',undefined,'lw-channel-tabs');conversation.append(channelBar);
      const binding=el('div',undefined,'lw-binding');conversation.append(binding);
      const accountChoice=field(binding,'Аккаунт','bind_account','','text',[]);
      const endpointChoice=field(binding,'Контакт компании','bind_endpoint','','text',[]);
      const bindNotice=el('p','','lw-muted');
      const bindButton=button('Открыть переписку',async()=>{
        if(syncBusy||!accountChoice.value||!endpointChoice.value)return;
        const chosenProvider=provider,account=accountChoice.value,endpoint=endpointChoice.value;
        stopRefresh();syncBusy=true;bindButton.disabled=true;
        try{
          const result=await request('/leads/'+data.id+'/bind','POST',{provider:chosenProvider,account_id:account,endpoint,approved:true});
          const fresh=await request('/leads/'+data.id);
          if(disposed||epoch!==token||provider!==chosenProvider)return;
          data.threads=fresh.threads;activeThread=result.thread_id;updateThreads();renderThread();
        }catch(e){if(!disposed&&epoch===token)bindNotice.textContent=errorText(e);return;}
        finally{syncBusy=false;updateBind();}
        if(!disposed&&epoch===token&&provider===chosenProvider&&activeThread)await refresh();
      },'primary');binding.append(bindButton,bindNotice);
      const threadChoice=field(conversation,'Сохранённая переписка','thread','','text',[]);
      const syncNotice=el('p','','lw-muted lw-sync-notice');
      const sync=button('Обновить выбранный диалог',()=>refresh());conversation.append(sync,syncNotice);
      const timeline=el('div',undefined,'lw-timeline');conversation.append(timeline);
      function updateBind(){
        const capable=provider!=='whatsapp'&&data.bind_available&&accounts.some(a=>a.id===accountChoice.value&&a.provider===provider&&a.read_available);
        bindButton.disabled=syncBusy||!capable||!endpointChoice.value;
      }
      function updateThreads(){
        const threads=data.threads.filter(t=>t.provider===provider);threadChoice.replaceChildren();
        for(const t of threads){const o=el('option',accountLabel(t.account_id)+' · '+t.endpoint);o.value=t.id;threadChoice.append(o);}
        if(!threads.length){const o=el('option','Нет привязанного диалога');o.value='';threadChoice.append(o);}
        threadChoice.value=threads.some(t=>t.id===activeThread)?activeThread:(threads[0]?.id||'');activeThread=threadChoice.value||null;
        threadChoice.disabled=!threads.length;sync.disabled=!data.sync_available||!activeThread||provider==='whatsapp'||syncBusy;
      }
      function chooseChannel(value){
        stopRefresh();provider=value;
        for(const b of channelBar.children)b.setAttribute('aria-pressed',String(b.dataset.provider===value));
        accountChoice.replaceChildren();
        const placeholder=el('option','Выберите аккаунт');placeholder.value='';accountChoice.append(placeholder);
        for(const a of accounts.filter(a=>a.provider===provider)){const o=el('option',a.label+(a.read_available?'':' · чтение недоступно'));o.value=a.id;o.disabled=!a.read_available;accountChoice.append(o);}
        endpointChoice.replaceChildren();
        const contactPlaceholder=el('option','Выберите контакт');contactPlaceholder.value='';endpointChoice.append(contactPlaceholder);
        for(const endpoint of data.channels[provider]||[]){const o=el('option',endpoint);o.value=endpoint;endpointChoice.append(o);}
        bindNotice.textContent=provider==='whatsapp'?'Чтение WhatsApp недоступно: адаптер не подключён.':provider==='email'?'Почта: только частичная история INBOX по адресу; Sent и выбор цепочки пока не подключены.':'Читается только выбранный контакт. Отправка отключена.';
        updateBind();updateThreads();renderThread();
        if(activeThread&&data.sync_available&&provider!=='whatsapp')scheduleRefresh(refresh);
      }
      for(const value of ['telegram','whatsapp','email']){const b=button(CHANNEL[value],()=>chooseChannel(value));b.dataset.provider=value;channelBar.append(b);}
      accountChoice.addEventListener('change',updateBind);endpointChoice.addEventListener('change',updateBind);
      async function refresh(){
        if(disposed||epoch!==token||pageHidden||doc.hidden||!activeThread||provider==='whatsapp'||!data.sync_available)return;
        if(syncBusy){scheduleRefresh(refresh);return;}
        const threadId=activeThread;syncBusy=true;sync.disabled=true;win.clearTimeout(refreshTimer);
        syncNotice.textContent='Обновление…';
        try{const fresh=await request('/leads/'+data.id+'/sync','POST',{thread_id:threadId});
          if(!disposed&&epoch===token&&activeThread===threadId){data.threads=fresh.threads;renderThread();syncNotice.textContent='История обновлена';failures=0;}
        }catch(e){failures=Math.min(failures+1,4);if(!disposed&&epoch===token&&activeThread===threadId)syncNotice.textContent=errorText(e);}
        finally{syncBusy=false;if(!disposed&&epoch===token&&activeThread===threadId){sync.disabled=false;updateBind();scheduleRefresh(refresh,30000*2**failures);}}
      }
      function renderThread() {
        timeline.replaceChildren();const thread=data.threads.find(t=>t.id===threadChoice.value);
        if(!thread){timeline.append(el('h3','Чтение диалогов не подключено'),el('p','Ссылка на контакт не подтверждает переписку. Здесь появятся только сообщения выбранного и подтверждённого диалога.','lw-muted'));return;}
        timeline.append(el('p',replyLabel(thread.reply),'lw-reply'));
        const c=thread.coverage;timeline.append(el('small','Проверено: '+(c.checked_at||'не проверено')+' · Охват: '+(c.since||'неизвестно')+' — '+(c.through||'неизвестно')));
        if(c.error)timeline.append(el('p','Последнее обновление не удалось. Сохранённая история оставлена.','lw-muted'));
        if(!thread.messages.length)timeline.append(el('p','В сохранённом охвате сообщений нет.','lw-empty'));
        for(const message of thread.messages){const item=el('article',undefined,'lw-message '+(message.direction==='outgoing'?'lw-outgoing':''));item.append(el('small',(message.direction==='outgoing'?'Исходящее':'Входящее')+' · '+message.timestamp+(message.edited?' · изменено':'')),el('p',message.deleted?'Сообщение удалено':message.text||''));timeline.append(item);}
      }
      threadChoice.addEventListener('change',()=>{stopRefresh();activeThread=threadChoice.value;renderThread();if(data.sync_available&&activeThread)scheduleRefresh(refresh);});chooseChannel(provider);
      const draft=field(conversation,'Локальный черновик — не отправляется','draft',data.draft,'textarea');draft.dataset.field='draft';
      conversation.append(el('p','Отправка отключена. Сохранение карточки не обращается к провайдеру.','lw-muted'));
      inspector.append(button('К диалогу',()=>root.classList.remove('lw-details-open'),'lw-details-toggle'),el('h2','Карточка компании'));
      const status=field(inspector,'Статус компании','business_status',data.status,'text',Object.entries(STATUS));status.dataset.field='status';
      const priority=field(inspector,'Приоритет','business_priority',String(data.priority),'text',[['0','Обычный'],['1','Низкий'],['2','Высокий'],['3','Срочный']]);priority.dataset.field='priority';
      const notes=field(inspector,'Заметки','notes',data.notes,'textarea');notes.dataset.field='notes';
      const saveMessage=el('p','');saveMessage.setAttribute('role','status');
      const save=button('Сохранить карточку',async()=>{
        const id=data.id,token=epoch;save.disabled=true;
        try {const fresh=await request('/leads/'+id,'PATCH',{revision:data.revision,changes:{status:status.value,priority:Number(priority.value),notes:notes.value,draft:draft.value}});
          if(!disposed&&epoch===token&&selected===id){detail=fresh;data.revision=fresh.revision;const row=rows.find(item=>item.id===id);if(row)Object.assign(row,{status:fresh.status,priority:fresh.priority,notes:fresh.notes,draft:fresh.draft,revision:fresh.revision});saveMessage.textContent='Сохранено локально';}
        }catch(e){if(!disposed&&epoch===token)saveMessage.textContent=errorText(e);}finally{save.disabled=false;}
      },'primary');inspector.append(save,saveMessage);
      inspector.append(el('h3','Факты и происхождение'));
      const facts=el('dl',undefined,'lw-facts');
      function fact(target,label,value,link){
        if(value===undefined||value===null||value===''||typeof value==='object')return;
        const dd=el('dd');dd.append(link?safeLink(String(value),link):el('span',String(value)));target.append(el('dt',label),dd);
      }
      const f=data.facts;
      fact(facts,'Название',f.name);fact(facts,'Ниши',categories(f));fact(facts,'Город',f.city);fact(facts,'Адрес',f.address);
      fact(facts,'Контактное лицо',f.contact_name);fact(facts,'Рейтинг',f.rating??'Неизвестно');
      fact(facts,'Отзывы',f.reviews??f.review_count??f.reviews_count??'Неизвестно');
      const branches=f.branches_count??f.branch_count??f.branches_min;
      fact(facts,'Филиалы',branches==null?'Неизвестно':(f.branches_exact===true?'':'Не менее ')+branches);
      fact(facts,'Источник',SOURCE[data.provider]||'Неизвестно');fact(facts,'Дата поиска',localDate(data.search_date));
      for(const url of [f.maps_url,f.website||f.site,...(Array.isArray(f.websites)?f.websites:[])].filter(v=>typeof v==='string'&&v))fact(facts,url===f.maps_url?'Карточка источника':'Сайт',url,url);
      const contactFacts=el('dd',undefined,'lw-contacts');contactItems(contactFacts,data.facts,data.channels);facts.append(el('dt','Контакты'),contactFacts);
      inspector.append(facts);
      const origins=el('details');origins.append(el('summary','История поиска · '+data.occurrences.length));
      const settingLabels={city:'Город',query:'Запрос',niche:'Ниша',category:'Категория',categories:'Категории',limit:'Лимит результатов',rating_min:'Рейтинг от',rating_max:'Рейтинг до',reviews_min:'Отзывы от',reviews_max:'Отзывы до',branches_min:'Филиалы от',branches_max:'Филиалы до',without_site:'Без сайта',phone_required:'Есть телефон'};
      for(const occurrence of data.occurrences){
        origins.append(el('h4',localDate(occurrence.search_date)));const settings=el('dl',undefined,'lw-facts');
        for(const [key,label]of Object.entries(settingLabels)){let value=occurrence.settings?.[key];if(Array.isArray(value))value=value.filter(v=>typeof v==='string'||typeof v==='number').join(' · ');if(typeof value==='boolean')value=value?'Да':'Нет';fact(settings,label,value);}
        origins.append(settings);
      }inspector.append(origins);
    }
    const legacy=el('details',undefined,'lw-legacy');legacy.append(el('summary','Прежняя очередь и шаблоны'));
    const legacyContent=el('div');legacy.append(legacyContent);if(!historyAPI)root.append(legacy);
    async function loadLegacy() {
      try {const data=await request('/legacy');if(disposed)return;legacyContent.replaceChildren();
        if(!data.items.length)legacyContent.append(el('p','Сохранённых прежних очередей нет.','lw-muted'));
        for(const item of data.items){
          legacyContent.append(el('p','Ручные отметки из прежней очереди. Не являются наблюдёнными сообщениями.','lw-muted'));
          // Preserve unknown legacy fields too; this is a read-only migration archive.
          legacyContent.append(el('pre',JSON.stringify(item.payload,null,2)));
        }
      }catch(e){if(!disposed)legacyContent.textContent=errorText(e);}
    }
    let legacyPayload=null;try{legacyPayload=JSON.parse(win.localStorage.getItem('repustar.mailings.workspace.v1')||'null');}catch(_){}
    if(legacyPayload&&!historyAPI){const migrate=button('Сохранить прежнюю очередь',async()=>{
      migrate.disabled=true;
      try{await request('/legacy','POST',legacyPayload);notice.textContent='Прежняя очередь сохранена отдельно; статусы не подтверждают сообщения.';await loadLegacy();}
      catch(e){notice.textContent=errorText(e);}finally{migrate.disabled=false;}
    });top.append(migrate);}
    loadLegacy();
    function keydown(e){if(e.key==='Escape'&&selected){e.preventDefault();close();}}
    function pop(){const id=win.history.state?.lwLead;if(id?.startsWith('history:')){const entry=historyEntries.find(e=>e.row.key===id.slice(8)&&e.jobId===win.history.state?.lwJob);if(entry)openPoint(entry,false);else close();}else if(id)open(id,false,win.history.state?.lwJob||null);else close();}
    doc.addEventListener('keydown',keydown);win.addEventListener('popstate',pop);
    doc.addEventListener('visibilitychange',visibility);win.addEventListener('pagehide',pagehide);
    showEmpty();request('/accounts').then(data=>{accounts=data.items||[];}).catch(()=>{}).finally(()=>{if(!disposed)reload();});
    return {reload,setSelection(value){selection=value;importButton.disabled=!selection?.keys?.length;},destroy(){disposed=true;stopRefresh();doc.removeEventListener('visibilitychange',visibility);win.removeEventListener('pagehide',pagehide);++epoch;++listEpoch;win.clearTimeout(timer);for(const c of requests)c.abort();doc.removeEventListener('keydown',keydown);win.removeEventListener('popstate',pop);root.replaceChildren();}};
  }
  global.RepustarLeads={mount};
})(window);
