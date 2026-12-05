// Настройки и Шаблоны рассылки.
// «Настройки» (слева внизу, над статусами) — порог «плохого» рейтинга.
// «Шаблоны» (Инструменты) — гибкий редактор шаблонов с подсказками слотов.
// Данные одни: .runtime/mailing-settings.json через /api/mailings/settings.
(function () {
  'use strict';

  var SLOTS = [
    ['название', 'имя компании'],
    ['город', 'город компании'],
    ['ниша', 'чем занимается компания'],
    ['точек', 'сколько точек/филиалов'],
    ['адрес', 'адрес главной точки'],
    ['рейтинг', 'рейтинг главной точки'],
    ['отзывы', 'число отзывов у главной точки'],
    ['худшая', 'самая плохая точка: адрес — рейтинг'],
    ['лучшей', 'самая хорошая точка: адрес — рейтинг'],
    ['плохие', 'все точки ниже порога: адрес — рейтинг, через запятую'],
    ['плохие 3', '3 худшие точки ниже порога'],
    ['сайт', 'адрес сайта компании'],
    ['vk', 'их страница VK'],
    ['telegram', 'их Telegram'],
    ['whatsapp', 'их WhatsApp'],
    ['дата', 'сегодняшняя дата']
  ];

  var CONDITIONS = [['universal', 'Всегда'], ['site', 'Если есть сайт'], ['no_site', 'Если НЕТ сайта'], ['social', 'Если только соцсети']];

  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  var settingsModal, templatesModal;

  function fetchSettings() {
    return fetch('/api/mailings/settings', { headers: { 'X-Repustar-Request': '1' } })
      .then(function (r) { return r.json(); });
  }

  function pushSettings(body) {
    return fetch('/api/mailings/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Repustar-Request': '1' },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); });
  }

  function openSettings() {
    settingsModal.hidden = false;
    var statusEl = $('ms-status');
    statusEl.textContent = 'Загружаю…';
    fetchSettings().then(function (s) {
      $('ms-threshold').value = s.rating_bad_below;
      statusEl.textContent = '';
    }).catch(function () { statusEl.textContent = 'Не удалось загрузить настройки'; });
  }

  function saveSettings() {
    var statusEl = $('ms-status');
    statusEl.textContent = 'Сохраняю…';
    pushSettings({ rating_bad_below: $('ms-threshold').value })
      .then(function (res) {
        if (!res.ok) { statusEl.textContent = 'Ошибка: ' + ((res.j && res.j.error) || 'не сохранено'); return; }
        $('ms-threshold').value = res.j.rating_bad_below;
        statusEl.textContent = 'Сохранено ✓';
      })
      .catch(function () { statusEl.textContent = 'Ошибка сети — не сохранено'; });
  }

  function templateBox(t) {
    var box = document.createElement('div');
    box.className = 'ms-template';
    var opts = CONDITIONS.map(function (c) { return '<option value="' + c[0] + '">' + c[1] + '</option>'; }).join('');
    box.innerHTML =
      '<input class="ms-t-title" placeholder="Название шаблона" value="' + esc((t && t.title) || '') + '">' +
      '<select class="ms-t-cond">' + opts + '</select>' +
      '<textarea class="ms-t-text" placeholder="Текст письма, внутри — слоты: наберите ["></textarea>' +
      '<button class="ms-t-del" type="button">Удалить</button>';
    box.querySelector('.ms-t-cond').value = (t && t.condition) || 'universal';
    box.querySelector('.ms-t-text').value = (t && t.text) || '';
    box.dataset.id = (t && t.id) || '';
    box.querySelector('.ms-t-del').addEventListener('click', function () { box.remove(); hideSuggest(); });
    wireSuggest(box.querySelector('.ms-t-text'));
    return box;
  }

  function openTemplates() {
    templatesModal.hidden = false;
    var statusEl = $('mt-status');
    statusEl.textContent = 'Загружаю…';
    var list = $('mt-templates');
    list.innerHTML = '';
    fetchSettings().then(function (s) {
      (s.templates || []).forEach(function (t) { list.appendChild(templateBox(t)); });
      statusEl.textContent = '';
    }).catch(function () { statusEl.textContent = 'Не удалось загрузить шаблоны'; });
  }

  function saveTemplates() {
    var statusEl = $('mt-status');
    statusEl.textContent = 'Сохраняю…';
    var templates = Array.prototype.map.call($('mt-templates').querySelectorAll('.ms-template'), function (box) {
      return {
        id: box.dataset.id || '',
        title: box.querySelector('.ms-t-title').value,
        condition: box.querySelector('.ms-t-cond').value,
        text: box.querySelector('.ms-t-text').value
      };
    });
    pushSettings({ templates: templates })
      .then(function (res) {
        if (!res.ok) { statusEl.textContent = 'Ошибка: ' + ((res.j && res.j.error) || 'не сохранено'); return; }
        var list = $('mt-templates');
        list.innerHTML = '';
        (res.j.templates || []).forEach(function (t) { list.appendChild(templateBox(t)); });
        statusEl.textContent = 'Сохранено ✓';
      })
      .catch(function () { statusEl.textContent = 'Ошибка сети — не сохранено'; });
  }

  function openBracketBefore(text, caret) {
    for (var i = caret - 1; i >= 0; i--) {
      if (text[i] === ']') return -1;
      if (text[i] === '[') return i;
    }
    return -1;
  }

  var suggestEl = null;

  function hideSuggest() { if (suggestEl) { suggestEl.remove(); suggestEl = null; } }

  function showSuggest(area, query) {
    var q = query.toLowerCase();
    var items = SLOTS.filter(function (s) { return q === '' || s[0].toLowerCase().indexOf(q) === 0; });
    hideSuggest();
    if (!items.length) return;
    suggestEl = document.createElement('div');
    suggestEl.className = 'ms-suggest';
    items.slice(0, 10).forEach(function (s) {
      var row = document.createElement('div');
      row.className = 'ms-suggest-item';
      row.innerHTML = '<b>[' + esc(s[0]) + ']</b><small>' + esc(s[1]) + '</small>';
      row.addEventListener('mousedown', function (e) { e.preventDefault(); applySlot(area, s[0]); });
      suggestEl.appendChild(row);
    });
    area.parentElement.appendChild(suggestEl);
    var rect = area.getBoundingClientRect();
    var host = area.parentElement.getBoundingClientRect();
    suggestEl.style.left = Math.max(4, rect.left - host.left) + 'px';
    suggestEl.style.top = (rect.bottom - host.top + 4) + 'px';
  }

  function applySlot(area, slot) {
    var caret = area.selectionStart;
    var text = area.value;
    var open = openBracketBefore(text, caret);
    if (open === -1) { hideSuggest(); return; }
    area.value = text.slice(0, open + 1) + slot + ']' + text.slice(caret);
    var pos = open + 1 + slot.length + 1;
    area.setSelectionRange(pos, pos);
    area.focus();
    hideSuggest();
  }

  function wireSuggest(area) {
    area.addEventListener('input', function () {
      var caret = area.selectionStart;
      var open = openBracketBefore(area.value, caret);
      if (open === -1) { hideSuggest(); return; }
      showSuggest(area, area.value.slice(open + 1, caret));
    });
    area.addEventListener('keydown', function (e) {
      if (!suggestEl) return;
      var rows = suggestEl.querySelectorAll('.ms-suggest-item');
      var idx = -1;
      rows.forEach(function (r, i) { if (r.classList.contains('active')) idx = i; });
      if (e.key === 'ArrowDown' && rows.length) {
        e.preventDefault();
        if (idx >= 0) rows[idx].classList.remove('active');
        rows[(idx + 1) % rows.length].classList.add('active');
      } else if (e.key === 'ArrowUp' && rows.length) {
        e.preventDefault();
        if (idx >= 0) rows[idx].classList.remove('active');
        rows[(idx - 1 + rows.length) % rows.length].classList.add('active');
      } else if (e.key === 'Enter' && rows.length) {
        e.preventDefault();
        var pick = rows[idx >= 0 ? idx : 0].querySelector('b').textContent.replace(/^\[|\]$/g, '');
        applySlot(area, pick);
      } else if (e.key === 'Escape') {
        hideSuggest();
      }
    });
    area.addEventListener('blur', function () { setTimeout(hideSuggest, 150); });
  }

  function init() {
    settingsModal = $('mailing-settings-modal');
    templatesModal = $('mailing-templates-modal');
    if (!settingsModal) return;
    $('open-mailing-settings').addEventListener('click', openSettings);
    $('ms-close').addEventListener('click', function () { settingsModal.hidden = true; hideSuggest(); });
    $('ms-save').addEventListener('click', saveSettings);
    settingsModal.addEventListener('mousedown', function (e) { if (e.target === settingsModal) { settingsModal.hidden = true; hideSuggest(); } });
    if (templatesModal) {
      $('open-mailing-templates').addEventListener('click', openTemplates);
      $('mt-close').addEventListener('click', function () { templatesModal.hidden = true; hideSuggest(); });
      $('mt-add-template').addEventListener('click', function () { $('mt-templates').appendChild(templateBox({})); });
      $('mt-save').addEventListener('click', saveTemplates);
      templatesModal.addEventListener('mousedown', function (e) { if (e.target === templatesModal) { templatesModal.hidden = true; hideSuggest(); } });
    }
  }

  // --- Страница /templates (Инструменты → Шаблоны) ---

  function mountPage(doc, opts) {
    var root = opts.root;
    root.innerHTML =
      '<div class="ms-page">' +
      '<label class="ms-threshold-row">Считать точку «плохой» при рейтинге ниже <input id="mt-page-threshold" type="number" step="0.1" min="1" max="4.9"></label>' +
      '<p class="ms-hint">Порог влияет на слоты [плохие], [плохие N], [худшая].</p>' +
      '<h4 class="ms-page-h4">Шаблоны</h4>' +
      '<div id="mt-page-templates"></div>' +
      '<button id="mt-page-add" type="button">+ Добавить шаблон</button>' +
      '<div class="ms-actions"><button id="mt-page-save" type="button">Сохранить</button></div>' +
      '<div id="mt-page-status" class="ms-status" role="status"></div>' +
      '</div>';
    var statusEl = root.querySelector('#mt-page-status');
    var list = root.querySelector('#mt-page-templates');
    var threshold = root.querySelector('#mt-page-threshold');

    function load() {
      statusEl.textContent = 'Загружаю…';
      fetchSettings().then(function (s) {
        threshold.value = s.rating_bad_below;
        list.innerHTML = '';
        (s.templates || []).forEach(function (t) { list.appendChild(templateBox(t)); });
        statusEl.textContent = '';
      }).catch(function () { statusEl.textContent = 'Не удалось загрузить шаблоны'; });
    }

    root.querySelector('#mt-page-add').addEventListener('click', function () { list.appendChild(templateBox({})); });
    root.querySelector('#mt-page-save').addEventListener('click', function () {
      statusEl.textContent = 'Сохраняю…';
      var templates = Array.prototype.map.call(list.querySelectorAll('.ms-template'), function (box) {
        return {
          id: box.dataset.id || '',
          title: box.querySelector('.ms-t-title').value,
          condition: box.querySelector('.ms-t-cond').value,
          text: box.querySelector('.ms-t-text').value
        };
      });
      pushSettings({ rating_bad_below: threshold.value, templates: templates })
        .then(function (res) {
          if (!res.ok) { statusEl.textContent = 'Ошибка: ' + ((res.j && res.j.error) || 'не сохранено'); return; }
          threshold.value = res.j.rating_bad_below;
          list.innerHTML = '';
          (res.j.templates || []).forEach(function (t) { list.appendChild(templateBox(t)); });
          statusEl.textContent = 'Сохранено ✓';
        })
        .catch(function () { statusEl.textContent = 'Ошибка сети — не сохранено'; });
    });
    load();
  }

  window.RepustarMailingTemplates = { mount: mountPage };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
