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
        detail = str(error)[:300]
        body = getattr(error, 'read', None)
        if callable(body):
            try:
                detail += ' | ответ сервиса: ' + body().decode('utf-8', 'replace')[:300]
            except Exception:
                pass
        code = getattr(error, 'code', '')
        return {'ok': False, 'error': (('код ' + str(code) + ' — ') if code != '' else '') + detail, 'model': model}


def handle(command, path, payload, settings_path, provider_factory=None):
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
        api_key = (payload.get("api_key") or "").strip()
        if not api_key:
            return 200, clear(settings_path)
        try:
            return 200, save(settings_path, api_key, payload.get("model") or "",
                             payload.get("base_url") or "")
        except ValueError as error:
            return 400, {"error": str(error)}
    return 405, {"error": "Метод не разрешён"}
