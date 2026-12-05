// Настройки рассылки: кнопка слева снизу, окно с порогом и шаблонами, подсказки слотов.
// Подсказки слотов работают как слеш-команды: набрал «[» — появился список с описаниями.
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

  var modal, listEl, thresholdInput, statusEl, suggestEl, activeBox = null;

  function $(id) { return document.getElementById(id); }

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  function openModal() {
    modal.hidden = false;
    statusEl.textContent = 'Загружаю…';
    fetch('/api/mailings/settings', { headers: { 'X-Repustar-Request': '1' } })
      .then(function (r) { return r.json(); })
      .then(function (s) {
        thresholdInput.value = s.rating_bad_below;
        listEl.innerHTML = '';
        (s.templates || []).forEach(function (t) { addTemplate(t); });
        statusEl.textContent = '';
      })
      .catch(function () { statusEl.textContent = 'Не удалось загрузить настройки'; });
  }

  function closeModal() { modal.hidden = true; hideSuggest(); }

  function addTemplate(t) {
    var box = document.createElement('div');
    box.className = 'ms-template';
    box.innerHTML =
      '<input class="ms-t-title" placeholder="Название шаблона" value="' + esc((t && t.title) || '') + '">' +
      '<select class="ms-t-cond">' +
      '<option value="universal">Всегда</option>' +
      '<option value="site">Если есть сайт</option>' +
      '<option value="no_site">Если НЕТ сайта</option>' +
      '<option value="social">Если только соцсети</option>' +
      '</select>' +
      '<textarea class="ms-t-text" placeholder="Текст письма, внутри — слоты: наберите ["></textarea>' +
      '<button class="ms-t-del" type="button">Удалить</button>';
    box.querySelector('.ms-t-cond').value = (t && t.condition) || 'universal';
    box.querySelector('.ms-t-text').value = (t && t.text) || '';
    box.querySelector('.ms-t-del').addEventListener('click', function () { box.remove(); hideSuggest(); });
    listEl.appendChild(box);
    wireSuggest(box.querySelector('.ms-t-text'));
  }

  function save() {
    var templates = Array.prototype.map.call(listEl.querySelectorAll('.ms-template'), function (box) {
      return {
        id: box.dataset.id || '',
        title: box.querySelector('.ms-t-title').value,
        condition: box.querySelector('.ms-t-cond').value,
        text: box.querySelector('.ms-t-text').value
      };
    });
    statusEl.textContent = 'Сохраняю…';
    fetch('/api/mailings/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Repustar-Request': '1' },
      body: JSON.stringify({ rating_bad_below: thresholdInput.value, templates: templates })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (!res.ok) { statusEl.textContent = 'Ошибка: ' + ((res.j && res.j.error) || 'не сохранено'); return; }
        listEl.innerHTML = '';
        (res.j.templates || []).forEach(function (t) { addTemplate(t); });
        thresholdInput.value = res.j.rating_bad_below;
        statusEl.textContent = 'Сохранено ✓';
      })
      .catch(function () { statusEl.textContent = 'Ошибка сети — не сохранено'; });
  }

  // --- Подсказки слотов ---

  function openBracketBefore(text, caret) {
    var open = -1;
    for (var i = caret - 1; i >= 0; i--) {
      var ch = text[i];
      if (ch === ']') return -1;
      if (ch === '[') { open = i; break; }
    }
    return open;
  }

  function hideSuggest() {
    if (suggestEl) { suggestEl.remove(); suggestEl = null; }
    activeBox = null;
  }

  function showSuggest(area, query) {
    var q = query.toLowerCase();
    var items = SLOTS.filter(function (s) { return s[0].toLowerCase().indexOf(q) === 0 || q === ''; });
    if (!items.length) { hideSuggest(); return; }
    hideSuggest();
    activeBox = area;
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
    modal = $('mailing-settings-modal');
    if (!modal) return;
    listEl = $('ms-templates');
    thresholdInput = $('ms-threshold');
    statusEl = $('ms-status');
    $('open-mailing-settings').addEventListener('click', openModal);
    $('ms-close').addEventListener('click', closeModal);
    $('ms-add-template').addEventListener('click', function () { addTemplate({}); });
    $('ms-save').addEventListener('click', save);
    modal.addEventListener('mousedown', function (e) { if (e.target === modal) closeModal(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
