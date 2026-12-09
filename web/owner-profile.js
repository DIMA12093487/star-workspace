// Инструменты → Персонализация: «Кто я» — профиль владельца для нейросети.
// Данные подставляются в персональные офферы и подсказки нейросети при переписке.
(function () {
  'use strict';

  function mount(doc, opts) {
    var root = opts.root;
    root.innerHTML =
      '<div class="ms-page ai-page">' +
      '<h3 class="ai-h3">Кто я</h3>' +
      '<p class="ms-hint">Расскажи нейросети о себе: она будет использовать это в офферах и подсказках сообщений, чтобы тексты звучали от твоего имени. Заполнять всё не обязательно.</p>' +
      '<form class="owner-profile" novalidate></form>' +
      '</div>';
    var profile = root.querySelector('.owner-profile');
    var fields = { name: 'Имя', activity: 'Чем занимаюсь', experience: 'Опыт/цифры', benefit: 'Чем полезен клиенту', city: 'Город' };
    Object.keys(fields).forEach(function (key) {
      var label = doc.createElement('label'), input = doc.createElement(['name', 'city'].includes(key) ? 'input' : 'textarea');
      label.className = 'ai-row'; label.textContent = fields[key]; input.name = key; input.maxLength = 1500;
      label.append(input); profile.append(label);
    });
    var saveProfile = doc.createElement('button'), profileStatus = doc.createElement('p');
    saveProfile.textContent = 'Сохранить профиль'; saveProfile.type = 'submit'; saveProfile.disabled = true;
    profileStatus.setAttribute('role', 'status'); profile.append(saveProfile, profileStatus);
    var profileUrl = '/api/mailings/owner-profile';
    fetch(profileUrl, { cache: 'no-store' }).then(function (r) { if (!r.ok) throw Error(); return r.json(); }).then(function (data) {
      Object.keys(fields).forEach(function (k) { profile.elements.namedItem(k).value = data[k] || ''; });
      saveProfile.disabled = false;
    }).catch(function () { profileStatus.textContent = 'Не удалось загрузить профиль. Обновите страницу.'; });
    profile.addEventListener('submit', async function (e) {
      e.preventDefault(); if (saveProfile.disabled) return; saveProfile.disabled = true;
      try {
        var body = Object.fromEntries(new FormData(profile));
        var r = await fetch(profileUrl, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Repustar-Request': '1' }, body: JSON.stringify(body) });
        if (!r.ok) throw Error(); profileStatus.textContent = 'Профиль сохранён ✓';
      } catch (error) { profileStatus.textContent = 'Не удалось сохранить профиль.'; } finally { saveProfile.disabled = false; }
    });
  }

  window.RepustarOwnerProfile = { mount: mount };
})();
