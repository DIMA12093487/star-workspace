# Frontend handoff / verification

Scope: only `web/index.html`, `web/app.js`, `web/style.css`, and `frontend-*` evidence/tests changed. Shared contract, reference requirements and backend untouched. No server, discovery run, import into production data, spreadsheet write, messaging action or installed dependency performed by this child.

## Implemented
- Original Repustar operate-first composition: sidebar Search/Leads; warm neutral palette, #346d9e/#548fe0; Windows-native Segoe UI deliberately chosen. Responsive layouts at 700/1150/1600 boundaries, controls/checkbox labels with 44px minimum targets.
- Yandex Maps only. Defaults match contract; six exact query presets. Query/city/count/no-site/known-network/time-budget controls, explicit server minimum-rating/reviews/phone settings from result filter values at launch.
- GET saved jobs and local leads on initial mount, never POST on load. POST start/cancel/import carry JSON + X-Repustar-Request:1. Browser supplies Origin.
- History selection, refresh preserving inspected job, status/progress/errors/limitations/actual shortfall, running/stopping/completed/partial/failed/cancelled/interrupted states. Active-job polling every 2.5s, 10s while errors are visible; one poll at a time; stale poll replies cannot overwrite newer task state. No polling for terminal-only history.
- Result/category/city/min-rating/min-reviews/phone/site/known-network filters. Unknown ratings/reviews do not satisfy positive minima. Unknown phone/contact fields render dash; no inferred messenger accounts.
- Individual/visible-all selection, selected count, import guarded against active searches, post-import GET leads readback, explicit local-staging/no-spreadsheet-write copy including mobile. Search selection is cleared upon history switch, refresh and navigation to avoid mixing sources.
- Actual company table and native modal inspector: source Maps URL, website, explicit contact arrays, rating, reviews, category, city, address, notes, evidence and timestamps. Native modal keyboard containment/Escape; close restores trigger focus, row checkbox rerender preserves keyboard focus.
- Incoming strings only textContent/createElement. General external links only HTTP(S), no userinfo; Maps links additionally exact Yandex host allowlist and Maps path. rel=noopener noreferrer. No runtime fixtures or fabricated CRM features.

## Executed tests
Command, from project directory:
```
C:/Users/coolf/AppData/Local/hermes/tools/node-26.7.0-win32-x64/node.exe --test frontend-test.cjs frontend-dom-test.cjs
C:/Users/coolf/AppData/Local/hermes/tools/node-26.7.0-win32-x64/node.exe --check web/app.js
```
Result: 8/8 tests passed, syntax check exit 0. Raw actual output: `frontend-verification.txt`.

Tests exercise exported real controller and actual mount/event bindings against finite TEST ONLY HTTP/DOM adapters: default load without writes, exact guarded start body, presets, filters, selection/select-all controller path, drawer/close focus, local import + GET verification, leads navigation, active polling, cancellation, interrupted text, safe links, untrusted company name rendering, unknown-value semantics, persisted history selection, refresh cleanup and stale/concurrent poll race protection. Fixture records exist only in test files and are never written into `.runtime`.

TDD observed failures before implementing each vertical slice: absent app/controller (1 failure), missing job/selection/link/filter methods (2 failures), absent browser surface/mount/boot (1 failure), checkbox keyboard focus loss (1 failure), refresh job selection regression (1 failure), parallel stale polling regression (1 failure). Final suite passes after fixes.

Source self-audit: operate composition, no centered marketing hero, decorative feature tiles, gradient/glass effects, monument stats, proprietary creator branding, monthly quotas, fake inbox/analytics, AI scores or source connectors.

## Explicit remaining verification
Parent owns browser + live-backend integration after backend is ready, including real HTTP server lifecycle and one bounded Maps request. This child intentionally did not start a server, browse production records, run Maps, contact Sheets, or claim real-browser screenshots. Native browser geometry/focus, 1440px/390px visual checks and real API persistence must be checked by parent; offline DOM adapter is not represented as Chromium verification.

## Reusable verification recipe
Keep fixtures strictly in frontend tests, mount real browser bindings against finite adapter, verify no startup POST, exercise one full start→filter→selection→details→import→leads path, simulate active→stopping→interrupted polling and stale in-flight requests, then run syntax/security assertions before attaching real backend. Never turn adapter fixtures into runtime seed data.
