# CRM v2 — pinned implementation contract (approved local build)

This contract scopes the first working release: unified customers, actual deals/stages/tasks, payments and honest analytics, owner/manager access, plus draft-template DOCX generation. Existing search/Google mirror/test chat stay intact. Remaining outbox/WhatsApp/scheduled automation remain separately tracked, not claimed as implemented. Parent integrates and deploys after acceptance. No live customer messages, Google writes, public hosting, cron activation or paid services.

## File ownership for parallel implementation
A domain: `crm_core.py`, `test_crm_core.py`, own evidence. B integrator/auth: `crm_http.py`, `crm_auth.py`, their tests, `server.py` (only owner), `start.cmd` only if needed; API/static routes. C UI: `web/crm.html`, `web/crm-app.js`, `web/crm.css`, `frontend-crm-test.cjs`, own verification evidence; NOT old web/app.js/index.html/style.css (parent links these later). D documents: `crm_documents.py`, `test_crm_documents.py`, template support files, own evidence. Nobody changes maps_reader.py, google_base.py, legacy helpers or `.runtime` during development. No worker stops/restarts live8766. Use temporary stores and TESTONLY data. Existing Store holds one process lock and an RLock/SQLite connection; new modules share that connection/lock inside parent process. Do not open a second Store over `.runtime`.

## Standard actor and errors
Trusted actor (constructed by auth, NEVER from submitted JSON): `{id:'local-owner',name:'Дима',role:'owner'}` or actual manager `{id:<uuid>,name:<string>,role:'manager'}`. Before passwords configured, existing loopback-only owner access continues; UI explicitly says local owner mode and manager creation is blocked until owner setup. After setup all existing business API routes require login, and legacy search/base/test-chat routes are owner-only for managers (no circumventing CRM record scope). Remote deployment forbidden until separately approved. Existing factory unit tests can retain auth-disabled defaults; production actual setup enables auth persistently.

Core raises ValueError(validation400), KeyError(notfound404), PermissionError(scope403), CRMConflict(conflict409, subclass RuntimeError). Router returns sanitized JSON errors, no SQL/secrets/filesystem traces. All POST use existing Host/Origin/X-Repustar-Request/JSON guards. No mutation through GET. Session cookies HttpOnly/SameSite=Strict, bounded lifetime; no secrets in URLs except one-time expiring hashed invite tokens. Never print credentials/tokens. Synthetic test passwords belong only to temporary fixtures, not production accounts.

## A: domain interface
`from crm_core import Core, CRMConflict`
`core = Core(store)` receives existing Store(db,lock,path); creates only prefixed CRM tables transactionally.
`core.snapshot(actor)` returns `{customers:[...],deals:[...],tasks:[...],employees:[...],stages:[...],analytics:{...},meta:{...}}` with every row, count and total filtered by trusted actor permissions. Owner all, manager assigned customers or customers with their assigned deals, their deals/tasks. Manager cannot claim another owner's records, alter owners, approve payments/expenses or read global totals/other-customer documents.
`core.execute(action, body, actor)` handles the named actions below and returns JSON-ready dictionaries. Reject unknown fields; optional fields may be omitted, never silently accept client actor/role or negative/nonfinite money.
`core.sync_sources(records, actor)` owner-only materializes canonical local customers from supplied trusted source records, preserves source_fields/status/links separately, idempotent org/domain/brand dedup. Return `{created:int,updated:int,duplicates:int}`. Origin/source identity stable; historical source Клиент never means a paid deal. New inbound application vs cold prospect distinguished. Existing records not dropped if snapshot empty/fails.
`core.document_context(actor,deal_id)` returns `{customer:<visible customer>,deal:<visible deal>,employee:<assigned employee or None>}` or403/404, used by documents for every operation/download scope.
`core.record_event(actor,deal_id,event_type,data)` trusted internal helper for document generation, not a raw public arbitrary-event endpoint.

Customer fields: `id,name,phone,email,notes,assigned_to,source_status,source_links,origin,revision,created_at,updated_at` (source_fields may also be preserved). `phone/email` may be blank/unknown; no inferred TG/WA accounts. Local edits never modify authoritative Google source. One customer has many deals.
Deal: `id,customer_id,title,stage,amount_kopeks,currency:'RUB',assigned_to,source,campaign_id,revision,created_at,updated_at,history`. Amount nullable when unknown; integer>=0 when supplied. No invented payment. Stages fixed IDs with Russian titles/colours: new(Новый контакт),contacted(Контакт установлен),trial(Пробный),negotiation(Согласование / договор),in_progress(Выполнение),awaiting_payment(Ожидаем оплату),paid(Оплачено),hold(Отложено),lost(Отказ). Text labels always alongside colour. CRM stages are separate from legacy staging qualification.
Task: `id,title,customer_id,deal_id,assigned_to,due_at,status:'open'|'done',revision,created_at,completed_at`. Strict timezone-aware dates. Tasks can link a customer/deal or standalone; manager only own. Stage transitions append audit events and create an idempotent next-action task when appropriate, never sending a message.
Employee: `id,name,role,active` (no login secret). Local owner seeded once. Auth integrator syncs employees via core.execute('employee.upsert',{id,name,role,active},owner), only trusted internal owner action.

Core action schemas (required unless marked optional):
- customer.create `{name,phone?,email?,notes?,assigned_to?}` -> `{customer}`.
- customer.update `{id,revision,name?,phone?,email?,notes?,assigned_to?}` -> `{customer}`.
- deal.create `{customer_id,title,amount_kopeks?,assigned_to?,source?,campaign_id?}` -> `{deal}`.
- deal.move `{id,revision,stage,note?}` -> `{deal}`. A paid move cannot invent payment; require actual recorded balance, including explicit free-trial semantics without counting revenue.
- deal.update `{id,revision,title?,amount_kopeks?,assigned_to?,source?,campaign_id?}` -> `{deal}`.
- task.create `{title,customer_id?,deal_id?,assigned_to?,due_at?}` -> `{task}`.
- task.update `{id,revision,title?,due_at?,status?}` -> `{task}`.
- payment.record `{deal_id,amount_kopeks,paid_at,reference?,operation_key}` owner-only, idempotent key/payload conflict; -> `{payment,deal}`. Partial payment does not mark full balance paid. No bank/payment integration claimed.
- expense.record `{amount_kopeks,incurred_at,kind:'ad'|'direct'|'other',campaign_id?,deal_id?,note?,operation_key}` owner-only -> `{expense}`.
- employee.upsert as above, internal owner-only.

Analytics in snapshot: real counts, stage_counts byid, received_kopeks, outstanding_kopeks (unknown-priced deals flagged), dated sales_series, employee_totals, conversion with explicit definition/cohort and numerator/denominator, campaign_metrics with data gaps. UI may iterate these objects, not require fake sample values. Known absence in this new ledger is not total historical zero: meta must label 'учёт в CRM с момента подключения; исторические оплаты не загружены'. Imported historical contacts not new leads for period. No profit/ROMI when direct costs/attribution unknown. Owner-only overall expenses; manager gets only own scoped sales/workload. Do not infer a historical sale from source status Клиент.

## B: auth and HTTP integration
`crm_http.Router(store)` creates/holds core/auth/docs objects (lazy docs import acceptable until built); integrates into existing handler with explicit GET/POST route dispatch. Avoid modifying existing APIs except opt-in persisted authentication gate after owner setup. Serve `/crm` and `/crm.html` ->crm.html, `/crm-app.js`, `/crm.css` via static allowlist. `/` remains existing search pending parent navigation link; manager cannot use legacy APIs after auth enabled.
GET `/api/crm/session` -> `{actor,auth_mode:'local_owner'|'authenticated'|'login_required',setup_required:boolean}`.
POST `/api/crm/auth/setup` `{login,password,name}` first-owner only; persist owner id local-owner, activate login gate, return session cookie+actor. POST `/api/crm/auth/login` `{login,password}`, POST `/api/crm/auth/logout` `{}`. Brute-force throttle, secret hashing, expiry/revocation/constant-time checks. Do not log body. Owner UI creates manager invite with POST `/api/crm/users/invite` `{login,name}` -> `{invite_path,expires_at}`; store only token hash, single use/expiry. GET session doesn't expose token. POST `/api/crm/auth/accept-invite` `{token,password}` -> manager session. Owner creates manager, not client-chosen role; prevents privilege escalation. Add needed user-list GET returning sanitizedusers onlyowner.
GET `/api/crm/workspace` ->core.snapshot(actor).
POST `/api/crm/source-sync` `{}` ->core.sync_sources(store.base.snapshot().rows + store.leads(),actor), reject missing/invalid authority instead of successful empty. This copies cached trusted sources into LOCALCRM only; no network on page load and no Google mutation. UI button explicitly 'Объединить существующую базу'. Parent may execute once after approved backup for initial materialization.
POST mappings: `/api/crm/customers/create|update`, `/api/crm/deals/create|update|move`, `/api/crm/tasks/create|update`, `/api/crm/payments/record`, `/api/crm/expenses/record` -> matching core actions. Unknown/malformed/extra fields fail.

## D: document interface and draft limits
`from crm_documents import Documents`
`docs=Documents(store, get_context=core.document_context, record_event=core.record_event)`.
`docs.config(actor)`, `docs.list(actor)`, `docs.save_issuer(body,actor)`, `docs.generate(body,actor)`, `docs.download(document_id,actor)` -> last returns `{bytes:...,filename:...,content_type:...}` for trusted route; do NOT JSON-serialize bytes.
GET `/api/crm/documents/config` -> `{issuer:{...},templates:[{id,title,version,approved:false,required_fields:[...]}],missing_issuer_fields:[...]}`.
POST `/api/crm/documents/issuer` owner only `{legal_name,tax_id,legal_address,bank_details,signatory}`; optionalall? blank values allowed for incomplete saved draft, validation beforegeneration; preserve values exact, never invent. Requisites are business data, not a payment card.
GET `/api/crm/documents` -> `{documents:[...]}` filter by assigned deal permissions.
POST `/api/crm/documents/generate` `{deal_id,template_id:'service_contract',draft:true,operation_key:uuid}` -> `{document:{id,number,status:'draft',download_url,template_version,created_at,deal_id}}`. Missing required values returns400 with `missing_fields` array, not fabricated values. Draft template is visibly unapproved, not ready for legal execution. Only truthfully offer implemented formats.
GET `/api/crm/documents/<hexid>/download` ->authenticated scoped DOCX bytes; strict IDs/storage path checking, no arbitrary paths. Generated files in ignored workspace private storage, not staticpublic.
Provide a GENERIC SERVICE-CONTRACT DRAFT because user has no template, with prominent ПРОЕКТ / НЕ СОГЛАСОВАН. Research current official primary legal sources before legal wording; do not promise enforceability. Subject references deal's explicit service/title/line description, not invented reputation services/real-customer claims. No fake signatures/guarantees. Contract generation is not signing, sending or paid status. DOCX template values must preserve body/tables/headers formatting and fail on unresolved placeholders. Template may have basic appendix/order. Actual issuer/customer mandatory requisite gaps remain until user fills them. Do not block unrelatedCRM workflows on missing legal data. No PDFs without verified renderer.

## C: frontend
New standalone CRM shell using existing pastel blue design variables; primary Operate surface. Top app title Repustar CRM; work pages Сегодня/Клиенты/Воронка/Задачи/Аналитика/Документы/Доступ. Clear owner-only link backto working search `/`; existing testchat legacy page retainsown restrictions. No new placeholder WhatsApp inbox/automatic send tabs claiming readiness. State unavailable features honestly in context.
- Auth/session UI first: local-owner banner and owner setup form, login, manager invite acceptance, owner manager-invite creation; passwords empty masked fields and never hardcoded. No automatic production accounts.
- Customer search/list/detail, source notes/status, assigned employee selection, revisions+conflicts. Explicit source-sync action.
- Create deals, board (real stage changes via backend, colour+text), values inrubles from integerkopecks, multipledeals/customer. Manager scoping frombackend, notjust hidden controls.
- Create/complete/reschedule tasks; due_today/overdue; task stage-rule markers/histories visible.
- Owner actual payment/expense recordforms, no pretend bankintegration. Amount conversion exact integervalidation, not floatdrift.
- Analytics charts SVG usingactualsnapshotdata; zero vs no-data aslabelled. Date filters onlyifbackendreallysupports; don'tfakefilters.
- Docs issuer form(owner), selectdeal/generate draftDOCX, missing-fieldfeedback, authenticated download andversion list. Unapproved legalstatus conspicuous.
- Test syntheticfixtures inNode; realbrowser test only isolatedtemporaryworkspace ifBready. No .runtimewrites orserverrestarts bychildren.
- No secrets in browser localStorage. Same-origin JSON header X-Repustar-Request=1. Passive GETs only onload; no autoimport/send/networkaccounts.

## Verification and delivery
Allchildren loadTDD andcaptureverticalRED/GREEN. Useexisting Google-enabled HermesPython3.11 orsystem3.14 with env -u PYTHONPATH; Node C:/Users/coolf/AppData/Local/hermes/tools/node-26.7.0-win32-x64/node.exe. Baseline112backend/25frontend andlegacy39mustremainworking. Syntheticfixtures neverseedproduction. Parentwillbackup andmaterializereal sourcecustomersonce; verifycomputedcanonicalcountagainstactualsourcearray, originalGoogle/status/stagingunchanged. Verifyoneactualtemporaryend-to-endowner→createcustomer/deal→move→task→payment→analytics→DOCX, managerdeniedothercustomer/payment/legacyAPI, restart persistence, 1440/390noJSerrors/overflow. Productionseparateowner setup isuseractionthroughmaskedform, notplaintextpasswordinchat.
