// Страница Инструменты → ИИ: подключение любой OpenAI-совместимой модели по API-ключу.
// Ключ хранится локально в .runtime/ai-settings.json, наружу — только маска.
(function () {
  'use strict';

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  function mount(doc, opts) {
    var root = opts.root;
    root.innerHTML =
      '<div class="ms-page ai-page">' +
      '<h3 class="ai-h3">Подключение нейросети для текстов</h3>' +
      '<p class="ms-hint">Подойдёт любая модель, работающая по OpenAI-формату: GLM (z.ai), Google Gemini (AI Studio), OpenRouter, OpenAI, DeepSeek и другие. Нужен API-ключ, название модели и адрес API от того сервиса, где взял ключ.</p>' +
      '<label class="ai-row">API-ключ <input id="ai-key" type="password" autocomplete="off" placeholder=""></label>' +
      '<label class="ai-row">Модель <input id="ai-model" type="text" placeholder="glm-5.4"></label>' +
      '<label class="ai-row">Адрес API <input id="ai-url" type="text" placeholder="https://api.z.ai/api/coding/paas/v4"></label>' +
      '<p class="ms-hint">Примеры: GLM — адрес https://api.z.ai/api/coding/paas/v4, модель glm-5.4. Google Gemini — адрес https://generativelanguage.googleapis.com/v1beta/openai, модель gemini-2.5-flash. OpenRouter — адрес https://openrouter.ai/api/v1, модель из их каталога.</p>' +
      '<div class="ms-actions">' +
      '<button id="ai-save" type="button">Сохранить</button>' +
      '<button id="ai-test" type="button">Проверить подключение</button>' +
      '<button id="ai-clear" type="button">Удалить ключ</button>' +
      '</div>' +
      '<div id="ai-status" class="ms-status" role="status"></div>' +
      '<div id="ai-answer" class="ai-answer" hidden></div>' +
      '</div>';
    var statusEl = root.querySelector('#ai-status');
    var keyEl = root.querySelector('#ai-key');
    var modelEl = root.querySelector('#ai-model');
    var urlEl = root.querySelector('#ai-url');
    var answerEl = root.querySelector('#ai-answer');

    var profile = doc.createElement('form');
    profile.className='owner-profile';
    var title=doc.createElement('h3');title.textContent='Кто я';profile.append(title);
    var fields={name:'Имя',activity:'Чем занимаюсь',experience:'Опыт/цифры',benefit:'Чем полезен клиенту',city:'Город'};
    Object.keys(fields).forEach(function(key){
      var label=doc.createElement('label'),input=doc.createElement(['name','city'].includes(key)?'input':'textarea');
      label.className='ai-row';label.textContent=fields[key];input.name=key;input.maxLength=1500;
      label.append(input);profile.append(label);
    });
    var saveProfile=doc.createElement('button'),profileStatus=doc.createElement('p');
    saveProfile.textContent='Сохранить профиль';saveProfile.type='submit';saveProfile.disabled=true;
    profileStatus.setAttribute('role','status');profile.append(saveProfile,profileStatus);
    root.querySelector('.ai-page').append(profile);
    var profileUrl='/api/mailings/owner-profile';
    fetch(profileUrl,{cache:'no-store'}).then(function(r){if(!r.ok)throw Error();return r.json();}).then(function(data){
      Object.keys(fields).forEach(function(k){profile.elements.namedItem(k).value=data[k]||'';});
      saveProfile.disabled=false;
    }).catch(function(){profileStatus.textContent='Не удалось загрузить профиль. Обновите страницу.';});
    profile.addEventListener('submit',async function(e){
      e.preventDefault();if(saveProfile.disabled)return;saveProfile.disabled=true;
      try{
        var body=Object.fromEntries(new FormData(profile));
        var r=await fetch(profileUrl,{method:'POST',headers:{'Content-Type':'application/json','X-Repustar-Request':'1'},body:JSON.stringify(body)});
        if(!r.ok)throw Error();profileStatus.textContent='Профиль сохранён.';
      }catch(error){profileStatus.textContent='Не удалось сохранить профиль.';}finally{saveProfile.disabled=false;}
    });

    function load() {
      fetch('/api/mailings/ai-settings', { headers: { 'X-Repustar-Request': '1' } })
        .then(function (r) { return r.json(); })
        .then(function (s) {
          if (s.configured) {
            keyEl.placeholder = 'Ключ задан (' + (s.key_hint || '••••') + ') — оставь пустым, чтобы не менять';
          } else {
            keyEl.placeholder = 'Вставь API-ключ';
          }
          modelEl.value = s.model || '';
          urlEl.value = s.base_url || '';
        })
        .catch(function () { statusEl.textContent = 'Не удалось загрузить настройки'; });
    }

    function save() {
      var key = keyEl.value.trim();
      if (!key) { statusEl.textContent = 'Вставь ключ в поле (пустое поле = оставить как есть)'; return null; }
      statusEl.textContent = 'Сохраняю…';
      return fetch('/api/mailings/ai-settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Repustar-Request': '1' },
        body: JSON.stringify({ api_key: key, model: modelEl.value.trim(), base_url: urlEl.value.trim() })
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { statusEl.textContent = 'Ошибка: ' + ((res.j && res.j.error) || 'не сохранено'); return null; }
          keyEl.value = '';
          load();
          statusEl.textContent = 'Сохранено ✓';
          return res.j;
        })
        .catch(function () { statusEl.textContent = 'Ошибка сети — не сохранено'; return null; });
    }

    function test() {
      answerEl.hidden = true;
      statusEl.textContent = 'Проверяю…';
      var ready = Promise.resolve();
      if (keyEl.value.trim()) ready = save();
      ready.then(function (saved) {
        if (saved === null) return; // ошибка сохранения — статус уже показан
        return fetch('/api/mailings/ai-test', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Repustar-Request': '1' }, body: '{}' })
          .then(function (r) { return r.json(); })
          .then(function (res) {
            if (res.ok) {
              statusEl.textContent = 'Модель ' + (res.model || '') + ' отвечает ✓';
              answerEl.hidden = false;
              answerEl.textContent = 'Ответ модели: ' + res.text;
            } else {
              statusEl.textContent = 'Не работает: ' + (res.error || 'причина неизвестна');
            }
          });
      }).catch(function () { statusEl.textContent = 'Ошибка сети'; });
    }

    function clear() {
      if (!win_confirm()) return;
      fetch('/api/mailings/ai-settings', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Repustar-Request': '1' }, body: JSON.stringify({ api_key: '' }) })
        .then(function (r) { return r.json(); })
        .then(function (s) {
          if(s.error || s.configured)throw Error();
          keyEl.value='';keyEl.placeholder = 'Вставь API-ключ';
          statusEl.textContent = 'Ключ удалён';
        })
        .catch(function () { statusEl.textContent = 'Ошибка сети'; });
    }

    function win_confirm() { return doc.defaultView.confirm('Удалить сохранённый ключ? Тексты перестанут генерироваться, пока не вставишь новый.'); }

    root.querySelector('#ai-save').addEventListener('click', save);
    root.querySelector('#ai-test').addEventListener('click', test);
    root.querySelector('#ai-clear').addEventListener('click', clear);
    load();
  }

  window.RepustarAIWorkspace = { mount: mount };
})();
