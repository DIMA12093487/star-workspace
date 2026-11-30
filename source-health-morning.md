# Утренняя проверка публичных источников — 15 октября 2026

Фактический запуск начат **2026-10-15 08:28:38.892893 +03:00** (05:28:38.892893 UTC). Это изолированная **non_emitting_diagnostic**, не discovery, не импорт и не активные production-коннекторы.

Перед запуском прочитаны `public_sources.py`, `maps_reader.py`, `test_public_sources.py`, `API_CONTRACT.md`, `README.md`, `NIGHT_BRIEF.md`, `REFERENCE_REQUIREMENTS.md`. Каталог доказательств до запуска отсутствовал.

## Команды и результат

Из `C:/Users/coolf/repustar-parser-panel`:

```bash
env -u PYTHONPATH python -B public_sources.py --evidence-dir evidence/public-sources-morning-20261015
env -u PYTHONPATH python -B -m unittest test_public_sources -v
```

Python 3.14.7. CLI завершён с кодом 0; suite завершён с кодом 0: **10 тестов, OK, 0.002 с**. Вызовы выполнялись через конечные subprocess с timeout, stdout/stderr сохранены в evidence. Сумма зарегистрированных source elapsed_seconds: **3.958 с** (не полное wall-clock время процесса).

Проверены все 4 allowlisted страницы: **5 записанных HTTP-запросов** с учётом одного редиректа 2ГИС, **1 распознанный каталог**, **3 источника без распознанного доступного каталога** (`errors` здесь включает browser gate и transport rejection). Повторов, пагинации и запросов detail-страниц не было.

| Источник | Реальный HTTP / статус диагностики | Наблюдение и ограничение |
|---|---|---|
| 2ГИС, клиники Москвы | 302 → 200; `browser_gate`; 2 HTTP-запроса | Редирект на `/museum`; сохранённая страница содержит `/museum/museum.js`. Каталог не подтверждён, 0 наблюдаемых office links. Gate не обходился. |
| ИНВИТРО, офисы Москвы | 200; `available_directory`; 1 HTTP-запрос | Распознаны 344 `div.offices_card`: **211 уникальных подходящих ссылок**, 0 повторных карточек, 133 карточки вне строгой области проверки. |
| СМ-Клиника, Ярославская | 401; `http_error`; 1 HTTP-запрос | Получен HTTP 401, 0 наблюдаемых office links. Не выполнялись авторизация, повтор или обход. |
| МЕДСИ, каталог клиник | 200; `transport_rejected` (`Blocked`); 1 HTTP-запрос | Сохранён HTML с заголовком «Клиники, больницы и клинико-диагностические центры МЕДСИ» и captcha-маркером. Страница отклонена существующим guard; 0 распознанных office links. Это **не доказательство реального captcha challenge**: guard проверяет маркеры во всём HTML, включая встроенные виджеты. |

## Что именно поддерживается

Единственный распознаваемый каталог в существующем коде — разметка ИНВИТРО: контейнер `div.offices_card`, ссылка `a.offices_card__link`, адрес `offices_card__address`. Для учёта нужны точный origin `https://www.invitro.ru`, путь `/offices/moscow/clinic.php`, query `ID=` с положительным целочисленным ID, отсутствие fragment и явный адрес `г. Москва`.

211 — число уникальных подходящих **ссылок, замеченных в одной странице**, не число квалифицированных лидов, проверенных действующих компаний или полное покрытие Москвы. 133 исключённых карточки не объявляются все иногородними: фильтр также проверяет origin, route, query и адрес. Статус работы офисов, контакты и detail-страницы не проверялись. Другие HTTP 200 не становятся поддержанными коннекторами. Локальный повторный анализ сохранённых HTML подтвердил счётчики ИНВИТРО и museum gate; он не отменяет транспортный отказ МЕДСИ и не выполнял сеть.

## Доказательства

Все пути относительно `C:/Users/coolf/repustar-parser-panel/`:

- `evidence/public-sources-morning-20261015/report.json` — первичный машинный отчёт CLI.
- `evidence/public-sources-morning-20261015/cli-stdout.json`, `cli-stderr.txt`, `cli-exit.txt` — вывод и код CLI.
- `evidence/public-sources-morning-20261015/test_public_sources.txt`, `test-exit.txt` — фактический результат 10 тестов.
- `evidence/public-sources-morning-20261015/evidence-verification.json` — локальная проверка 5 HTTP metadata, размеров HTML, маркеров и повторного разбора сохранённых страниц.
- `evidence/public-sources-morning-20261015/2gis_moscow/6eed788f377780f8f511.html` и `.json` — HTTP 302.
- `evidence/public-sources-morning-20261015/2gis_moscow/d1a7544fcc644a4e9266.html` и `.json` — HTTP 200 museum gate.
- `evidence/public-sources-morning-20261015/invitro_moscow/4259ec3f060ba5c73cff.html` и `.json` — HTTP 200, распознанные office cards.
- `evidence/public-sources-morning-20261015/smclinic/67043201124dc4f5806a.html` и `.json` — HTTP 401.
- `evidence/public-sources-morning-20261015/medsi/f18f603cc0d195c371e2.html` и `.json` — HTTP 200, guard rejection.

## Границы

Отчёт CLI подтверждает `discovery_enabled=false`, `leads_emitted=0`, `sheets_accessed=false`; у каждого источника `detail_pages_fetched=0`. Запись ограничена новым `evidence/public-sources-morning-20261015/` и этим файлом. Код, runtime, глобальные настройки и другие проекты не изменялись; bytecode-запись отключена `-B`. Не было установок, signup, сообщений, Sheets-вызовов или включения production-интеграции. Существующий fail-closed Sheets-дедуп для будущего discovery не обходился и не менялся.
