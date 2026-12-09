(function(win){'use strict';
 const api='/api/messages/lead-catalog',sources={yandex:'Яндекс Карты',google:'Google Карты','2gis':'2ГИС',manual:'Вручную'},kinds={yandex:'maps',google:'google_maps','2gis':'dgis'},channels={telegram:'Telegram',whatsapp:'WhatsApp',vk:'VK',email:'Почта'};
 const sourceKey='repustar.simple.lead-history-source.v1',identity=(source,key)=>JSON.stringify([source,key]);
 const contactKinds=['phones','emails','telegram','whatsapp','vk'];
 function contactKey(kind,value){if(kind==='phones')return value.replace(/\D/g,'').replace(/^8(?=\d{10}$)/,'7');if(kind==='emails')return value.toLowerCase();if(value.startsWith('@'))return value.slice(1).toLowerCase();try{const u=new URL(value);return (kind==='whatsapp'&&u.searchParams.get('phone'))||u.pathname.replace(/^\/+|\/+$/g,'').toLowerCase()||value.toLowerCase();}catch{return value.toLowerCase();}}
 function combine(kind,base,found){const out=[],seen=new Set();for(const value of [...(base||[]),...(found||[])]){if(typeof value!=='string')continue;const key=contactKey(kind,value);if(key&&!seen.has(key)){seen.add(key);out.push(kind==='telegram'&&value.startsWith('@')?'https://t.me/'+value.slice(1):value);}}return out;}
 function mount(doc,change,environment={}){
  const $=id=>doc.getElementById(id),el=(tag,value)=>{const n=doc.createElement(tag);if(value!==undefined)n.textContent=value;return n;};
  const button=(text)=>{const n=el('button',text);n.type='button';return n;};
  const field=(parent,text,tag='input')=>{const label=el('label',text),n=el(tag);label.append(n);parent.append(label);return n;};
  const fetcher=environment.fetch||win.fetch.bind(win);
  async function request(path=api,method='GET',body){const r=await fetcher(path,{method,cache:'no-store',signal:win.AbortSignal.timeout(20000),headers:{'Content-Type':'application/json','X-Repustar-Request':'1'},...(body===undefined?{}:{body:JSON.stringify(body)})});if(!r.ok)throw Error(r.status===409?'Карточка изменилась. Обновите страницу.':r.status===400?'Проверьте поля и формат контактов.':'Не удалось выполнить действие.');return r.json();}
  let catalog=[],index=new Map(),editing=null;
  const formFilters=$('history-filter-form'),head=$('history-filter-heading').parentElement,controls=el('div');controls.className='lead-history-head-actions';head.append(controls);controls.append($('history-reset-filters'));
  const open=button('Добавить лид');open.id='lead-new';controls.append(open);$('history-filter-heading').textContent='Фильтры лидов';
  const group=el('div'),source=field(group,'Источник','select');source.id='lead-history-source';group.className='lead-history-source';formFilters.firstElementChild.append(group);
  function option(id,text){const n=el('option',text);n.value=id;source.append(n);}
  option('','Все источники');for(const [id,label]of Object.entries(sources))option(id,label);
  const archiveOption=el('option','Архив');archiveOption.value='archive';
  let savedSource='';try{savedSource=win.localStorage.getItem(sourceKey)||'';}catch{}
  source.value=Object.hasOwn(sources,savedSource)?savedSource:'';source.addEventListener('change',()=>{savedSource=source.value;try{win.localStorage.setItem(sourceKey,savedSource);}catch{}change();});
  const status=el('p');status.id='lead-history-status';status.setAttribute('role','status');$('history-filter-panel').after(status);
  const dialog=el('dialog');dialog.id='lead-new-dialog';dialog.setAttribute('aria-labelledby','lead-new-title');const title=el('h2','Добавить лид');title.id='lead-new-title';const close=button('Закрыть');const form=el('form');form.className='lead-history-form';const name=field(form,'Компания или имя');name.required=true;name.maxLength=300;const person=field(form,'Контактное лицо');person.maxLength=300;
  const inputs={};for(const [code,label]of Object.entries(channels)){inputs[code]=field(form,label);inputs[code].maxLength=2048;}inputs.telegram.placeholder='@username';inputs.email.type='email';
  const extra={address:field(form,'Адрес'),city:field(form,'Город'),category:field(form,'Ниша'),site:field(form,'Сайт')};
  const notes=field(form,'Заметка','textarea');notes.maxLength=5000;const problem=el('p');problem.setAttribute('role','status');const submit=el('button','Сохранить лид');submit.type='submit';dialog.append(title,form);doc.body.append(dialog);
  const editContacts={};for(const [code,label]of Object.entries(channels)){const f=field(form,label+' — по одному контакту на строку','textarea');f.rows=2;f.maxLength=16000;editContacts[code==='email'?'emails':code]=f;}
  const footer=el('div');footer.className='lead-form-footer';footer.append(close,submit);form.append(problem,footer);
  const mapGroup=el('div');mapGroup.className='lead-map-fill';const mapLink=field(mapGroup,'Ссылка на карточку Яндекс Карт');mapLink.maxLength=2048;mapLink.inputMode='url';mapLink.placeholder='https://yandex.ru/maps/org/…';const fill=button('Подтянуть данные'),mapStatus=el('p');mapStatus.setAttribute('role','status');mapGroup.append(fill,mapStatus);form.prepend(mapGroup);
  let mapEpoch=0,mapToken=null;
  mapLink.addEventListener('input',()=>{++mapEpoch;mapToken=null;fill.disabled=false;mapStatus.textContent='';});
  fill.addEventListener('click',async()=>{if(fill.disabled||submit.disabled)return;const url=mapLink.value.trim();if(!url){mapStatus.textContent='Вставьте полную ссылку на организацию.';mapLink.focus();return;}
   const token=++mapEpoch;mapToken=null;fill.disabled=true;mapStatus.textContent='Проверяем карточку…';
   try{const r=await request(api+'/yandex-preview','POST',{url});if(token!==mapEpoch||!dialog.open)return;let count=0;
    for(const [key,input]of Object.entries({name,...extra})){const value=r.fields?.[key];if(!input.value.trim()&&typeof value==='string'&&value){input.value=value;count++;}}
    mapToken=r.card_token||null;const c=r.card;
    const added=contactKinds.reduce((n,k)=>{const base=k==='phones'?editing?.phones||[]:editing?(editContacts[k]?.value||'').split(/\r?\n/).map(v=>v.trim()).filter(Boolean):[inputs[k==='emails'?'email':k]?.value?.trim()].filter(Boolean);return n+combine(k,base,c?.contacts?.[k]).length-combine(k,base,[]).length;},0);
    mapStatus.textContent=c?[(r.source==='saved'?'Данные из сохранённой карточки.':'Данные из Яндекс Карт.'), 'Рейтинг: '+(c.rating??'не указан')+' · Отзывов: '+(c.reviews??'не указано')+' · Филиалы: '+(c.branches?(c.branches.exact?'':'найдено ')+c.branches.count:'не подтверждены')+'.','Новых контактов: '+added+'.','Сохраните лид, чтобы обновить таблицу.'].join(' '):count?'Данные заполнены. Сохраните лид.':'Пустых полей для найденных данных нет.';
   }catch{if(token===mapEpoch&&dialog.open)mapStatus.textContent='Не удалось прочитать карточку. Проверьте полную ссылку или заполните поля вручную.';}
   finally{if(token===mapEpoch)fill.disabled=false;}
  });
  mapLink.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();fill.click();}});
  const fields={name,contact_name:person,...extra,notes};for(const [key,limit]of Object.entries({address:500,city:200,category:300,site:2048}))fields[key].maxLength=limit;
  function showEditor(row,jobId,item){++mapEpoch;mapToken=null;fill.disabled=false;mapStatus.textContent='';form.reset();if(row?.yandex_card?.url)mapLink.value=row.yandex_card.url;editing=row?{jobId,key:row.key,revision:item?.edit?.revision||0,initial:{},phones:row.phones}:null;title.textContent=row?'Редактировать лид':'Добавить лид';problem.textContent='';
   for(const f of Object.values(inputs)){f.parentElement.hidden=!!row;f.disabled=!!row;}
   for(const f of Object.values(editContacts))f.parentElement.hidden=!row;
   if(row){for(const [key,input]of Object.entries(fields)){input.value=typeof row[key]==='string'?row[key]:'';editing.initial[key]=input.value.trim();}for(const [key,input]of Object.entries(editContacts)){input.value=(Array.isArray(row[key])?row[key]:[]).filter(v=>typeof v==='string').join('\n');editing.initial[key]=input.value;}}
   dialog.showModal();name.focus();}
  open.addEventListener('click',()=>showEditor());close.addEventListener('click',()=>{if(!submit.disabled)dialog.close();});dialog.addEventListener('cancel',event=>{if(submit.disabled)event.preventDefault();});
  async function load(){try{const data=await request();catalog=Array.isArray(data.items)?data.items:[];index=new Map(catalog.map(r=>[identity(r.source,r.key),r]));if(catalog.some(r=>r.archived)){if(!archiveOption.parentNode)source.append(archiveOption);if(savedSource==='archive')source.value='archive';}else{archiveOption.remove();if(source.value==='')savedSource='';}change();return true;}catch{status.textContent='Не удалось загрузить данные лидов.';return false;}}
  form.addEventListener('submit',async event=>{event.preventDefault();if(submit.disabled)return;if(fill.disabled){problem.textContent='Дождитесь загрузки карточки.';return;}if(!name.value.trim()){problem.textContent='Введите название компании или имя.';return;}
   const picked={};for(const [code,input]of Object.entries(inputs))if(input.value.trim())picked[code]=[input.value.trim()];submit.disabled=true;close.disabled=true;
   try{if(editing){const changes={};for(const [key,input]of Object.entries(fields))if(input.value.trim()!==editing.initial[key])changes[key]=input.value.trim();for(const [key,input]of Object.entries(editContacts))if(input.value!==editing.initial[key])changes[key]=input.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
     if(mapToken)changes.yandex_card=mapToken;
     if(!Object.keys(changes).length){dialog.close();return;}
     await request(api+'/edit','PATCH',{job_id:editing.jobId,key:editing.key,revision:editing.revision,changes});dialog.close();if($('details').open)$('details').close();status.textContent=await load()?'Изменения сохранены.':'Изменения сохранены. Обновите страницу.';return;}
    await request(api+'/manual','POST',{name:name.value.trim(),contact_name:person.value.trim(),notes:notes.value,channels:picked,...Object.fromEntries(Object.entries(extra).map(([k,v])=>[k,v.value.trim()])),...(mapToken?{yandex_card:mapToken}:{})});form.reset();dialog.close();savedSource='manual';source.value='manual';source.dispatchEvent(new win.Event('change'));status.textContent=await load()?'Лид добавлен. Если его не видно, проверьте активные фильтры.':'Лид сохранён, но список не обновился. Перезагрузите страницу.';}
   catch(e){problem.textContent=e.message;}finally{submit.disabled=false;close.disabled=false;}
  });
  function edited(row,item){const f=item?.edit?.fields||{},merged={...row,...f,lead_status:item?.status||'new'};if(Object.hasOwn(f,'category'))merged.categories=f.category?[f.category]:[];if(Object.hasOwn(f,'site'))merged.site_present=!!f.site||null;if(f.telegram)merged.telegram=f.telegram.map(v=>v.startsWith('@')?'https://t.me/'+v.slice(1):v);const c=merged.yandex_card;if(c){let b=c.branches;const amount=merged.exact_city_count||merged.branches_min;if(['city','moscow_region'].includes(merged.branch_scope)&&Number.isSafeInteger(amount)&&amount>0&&(!b||!b.exact&&amount>b.count))b={count:amount,scope:merged.branch_scope,exact:!!merged.exact_city_count||merged.branches_exact===true,city:merged.city};Object.assign(merged,{yandex_card:{...c,branches:b},rating:merged.rating>0?merged.rating:c.rating,reviews:Number.isSafeInteger(merged.reviews)&&merged.reviews>=0&&(merged.reviews>0||merged.rating>0)?merged.reviews:c.reviews,branch_scope:b?.scope,branches_min:b?.count,branches_exact:b?.exact===true,exact_city_count:b?.exact?b.count:null});for(const k of contactKinds)merged[k]=combine(k,merged[k],c.contacts?.[k]);}return merged;}
  function entries(jobs,filters,base){
   const selected=source.value,out=[],show=(code,key)=>selected==='archive'?index.get(identity(code,key))?.archived===true:index.get(identity(code,key))?.archived!==true;
   for(const [code,kind]of Object.entries(kinds))if(!selected||selected===code||selected==='archive'){
    for(const entry of base(jobs.filter(j=>(j.kind||'maps')===kind),filters))if(show(code,entry.row.key))out.push({...entry,row:edited(entry.row,index.get(identity(code,entry.row.key))),source:code});
   }
   if(!selected||selected==='manual'||selected==='archive')for(const item of catalog)if(item.source==='manual'&&item.lead_id&&show('manual',item.key)){
    const c=item.channels||{},row={...item.facts,key:item.key,source:'manual',notes:item.notes,emails:c.email||[],telegram:(c.telegram||[]).map(s=>s.startsWith('@')?'https://t.me/'+s.slice(1):s),whatsapp:c.whatsapp||[],vk:[...(c.vk||[]),...(c.vk_community||[])]};
    out.push({row:edited(row,item),source:'manual',jobId:'manual:'+item.lead_id,foundAt:item.date,query:'',city:''});
   }
   return out;
  }
  function editButton(row,jobId,code,inRow=false){const edit=button(inRow?'':'Редактировать');if(inRow){edit.className='lead-row-edit';edit.title='Редактировать';edit.setAttribute('aria-label','Редактировать: '+(row.name||'Без названия'));
   const svg=doc.createElementNS('http://www.w3.org/2000/svg','svg'),path=doc.createElementNS(svg.namespaceURI,'path');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');svg.setAttribute('focusable','false');path.setAttribute('d','M13.5 6.5l4 4M4 20l4.2-1 11-11a2.8 2.8 0 0 0-4-4l-11 11L4 20Z');svg.append(path);edit.append(svg);
  }edit.addEventListener('click',()=>showEditor(row,jobId,index.get(identity(code,row.key))));return edit;}
  function decorateDetails(body,row,jobId,code){const item=index.get(identity(code,row.key));if(row.contact_name)body.append(el('p','Контактное лицо: '+row.contact_name));if(row.notes)body.append(el('p','Заметка: '+row.notes));body.append(editButton(row,jobId,code));if(!item?.lead_id)return;
   const action=button(item.archived?'Восстановить':'В архив');body.append(action);action.addEventListener('click',async()=>{action.disabled=true;try{await request(api+'/'+encodeURIComponent(item.lead_id),'PATCH',{archived:!item.archived,revision:item.revision});$('details').close();status.textContent=await load()?(item.archived?'Лид восстановлен.':'Лид в архиве.'):'Изменение сохранено. Обновите страницу.';}catch(e){action.after(el('p',e.message));action.disabled=false;}});
  }
  return {load,entries,decorateDetails,editButton,sourceName:code=>sources[code]||'',reset(){savedSource='';source.value='';source.dispatchEvent(new win.Event('change'));}};
 }
 win.RepustarLeadCatalog={mount};
})(window);
