# -*- coding: utf-8 -*-
"""GET/POST /api/mailings/ai-settings — ключ ИИ для черновиков, вводится прямо в панели.

GET  → {configured, model, base_url, key_hint} — полный ключ НИКОГДА не возвращается.
POST {api_key, model?, base_url?} → сохранить в .runtime/ai-settings.json (атомарно).
POST {api_key: ''} → сбросить ключ (черновики станут шаблонными).

Секреты не логируются и не попадают в ответы: наружу только маска «••••+последние 4».
"""
from __future__ import annotations

import json
import os

from account_cache import atomic_write

DEFAULT_MODEL = "glm-5.4"
DEFAULT_BASE_URL = "https://api.z.ai/api/coding/paas/v4"


PROFILE_FIELDS = {'name':'Имя','activity':'Чем занимаюсь','experience':'Опыт/цифры',
                  'benefit':'Чем полезен клиенту','city':'Город'}


def owner_profile(settings_path):
    data = load_settings(settings_path.with_name('owner-profile.json'))
    return {k:data[k] if isinstance(data.get(k),str) else '' for k in PROFILE_FIELDS}


def _profile_request(method, settings_path, payload):
    if method == 'GET':
        return 200, owner_profile(settings_path)
    if method != 'POST':
        return 405, {'error':'Метод не разрешён'}
    if (not isinstance(payload,dict) or set(payload) != PROFILE_FIELDS.keys() or
            any(not isinstance(v,str) or len(v)>1500 for v in payload.values())):
        return 400, {'error':'Проверьте поля профиля. Допустимо до 1500 символов на поле.'}
    values = {k:v.strip() for k,v in payload.items()}
    atomic_write(settings_path.with_name('owner-profile.json'),json.dumps(values,ensure_ascii=False).encode())
    return 200, values


def _mask(key):
    key = (key or "").strip()
    if not key:
        return ""
    tail = key[-4:] if len(key) >= 8 else "••••"
    return "••••" + tail


def load_settings(settings_path):
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def status(settings_path):
    data = load_settings(settings_path)
    key = (data.get("api_key") or "").strip()
    return {
        "configured": bool(key),
        "model": (data.get("model") or DEFAULT_MODEL).strip()[:80],
        "base_url": (data.get("base_url") or DEFAULT_BASE_URL).strip()[:200],
        "key_hint": _mask(key),
    }


def save(settings_path, api_key, model="", base_url=""):
    api_key = (api_key or "").strip()
    if len(api_key) < 12:
        raise ValueError("Ключ слишком короткий — проверь, что вставил целиком")
    data = {
        "api_key": api_key,
        "model": (model or DEFAULT_MODEL).strip()[:80],
        "base_url": (base_url or DEFAULT_BASE_URL).strip()[:200],
    }
    atomic_write(settings_path, json.dumps(data, ensure_ascii=False).encode("utf-8"))
    return status(settings_path)


def clear(settings_path):
    try:
        os.remove(settings_path)
    except FileNotFoundError:
        pass
    return status(settings_path)


def ai_test(settings_path, provider_factory=None):
    """Пробный запрос к подключённой модели: ok+текст или человеческая ошибка."""
    if provider_factory is not None:
        provider = provider_factory()
    else:
        from mailing_personalize_api import provider_from_settings
        provider = provider_from_settings(settings_path)
    if provider is None:
        return {'ok': False, 'error': 'Ключ не настроен — вставь API-ключ и сохрани'}
    model = getattr(provider, 'model', '')
    try:
        text = (provider.draft('Поприветствуй пользователя от своего имени. Формат строго: «Привет, я модель <твоё точное название>, готова писать тексты!» — одно предложение, без ничего лишнего.') or '').strip()
        if not text:
            return {'ok': False, 'error': 'Модель ответила пустым текстом. Попробуй другую модель (бесплатные иногда так делают) или нажми проверку ещё раз.', 'model': model}
        if model and model.lower() not in text.lower():
            text = f'{text} (в поле указана модель: {model})'
        return {'ok': True, 'text': text, 'model': model}
    except Exception as error:
        code = getattr(error, 'code', None)
        return {'ok': False, 'error': 'Модель недоступна' + (f' (HTTP {code})' if type(code) is int else ''),
                'model': model}


def handle(command, path, payload, settings_path, provider_factory=None):
    if path == '/api/mailings/owner-profile':
        return _profile_request(command,settings_path,payload)
    if path.endswith('/api/mailings/ai-test'):
        if command != 'POST':
            return 405, {'error': 'Метод не разрешён'}
        return 200, ai_test(settings_path, provider_factory=provider_factory)
    if not path.endswith('/api/mailings/ai-settings'):
        return 405, {'error': 'Метод не разрешён'}
    if command == "GET":
        return 200, status(settings_path)
    if command == "POST":
        if not isinstance(payload, dict):
            return 400, {"error": "Нужен JSON"}
        if not isinstance(payload.get("api_key"),str) or any(not isinstance(payload[k],str) for k in ("model","base_url") if k in payload):
            return 400, {"error":"Проверьте поля подключения"}
        api_key = payload["api_key"].strip()
        if not api_key:
            return 200, clear(settings_path)
        try:
            return 200, save(settings_path, api_key, payload.get("model") or "",
                             payload.get("base_url") or "")
        except ValueError as error:
            return 400, {"error": str(error)}
    return 405, {"error": "Метод не разрешён"}
