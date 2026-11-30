# Maps filter toggles contract

## API and UI

Six boolean switches:

| Switch | Retained value / behavior |
| --- | --- |
| `rating_enabled` | `rating_min` and `rating_max`; both bounds ignored when false |
| `reviews_enabled` | `reviews_min`; ignored when false |
| `branches_enabled` | `branches_min`; false means point discovery, no network-only verification or chain collapse |
| `site_enabled` | `site_mode` (`any`, `with`, `without`); ignored when false |
| `hide_networks` | Existing explicit on/off switch; true rejects an observed chain ID |
| `phone_required` | Existing explicit on/off switch; true requires a public phone after enrichment |

The last two were already booleans and do not need redundant enable flags. All six are strictly boolean. Every stored threshold is still type/range validated even when disabled. Rating bound ordering is validated only while `rating_enabled` is true (also the legacy default); disabled 4–3 bounds remain stored but ignored until re-enabled. The branches/hide-networks conflict only applies while the branches switch is enabled and the minimum exceeds one.

For backward compatibility, omitted new flags mean **true**. Legacy requests/history/drafts keep their old interpretation; neutral defaults remain rating 0–5, reviews 0, branches 1, site any, hidden networks false, required phone false. No implicit 4-branch / 4.2-rating restriction.

UI controls use the same flags for local result filtering and submitted settings. Disabled threshold controls retain values in the local draft. Reload restores both values and switches. Website condition uses the same select for backend and view; the earlier “only without site” checkbox is a synchronized shortcut. Both network checkboxes are synchronized. Explicit history selection restores that job's settings (legacy flags default true) and clears view-only category/city filters. Refresh alone preserves the draft.

“Reset” clears values to neutral defaults and disables all optional switches, including both network controls and phone requirement. The review-agency preset explicitly enables rating and branches, sets 0–4.2 / 4 points / 6 passes, and turns off hiding networks; other user choices remain unchanged. Merely turning those switches off does not erase 4.2 or 4.

`site_present` records whether the source contained an official website even when its URL is unsafe and therefore not exposed/fetched. This prevents the local “without website” filter from disagreeing with backend qualification. Historical rows without that field fall back to their saved `site`.

## Remaining restrictions (intentionally unchanged)

- Exact source-confirmed city, active/open status, valid SSR organization identity; no closed/unverified organizations.
- Fail-closed read-only Google dedup plus local lead dedup and fixed excluded brand names **Cofix / Кофикс / Слепая Курица**. No switch bypasses these checks.
- Ordinary point discovery omits promoted SSR businesses; enabled network mode (minimum >1) may use structured promoted businesses, never ad banners.
- Enabled network mode requires actual matching-chain, unique-address, active branches in the chosen city and returns one representative per chain; unknown counts are not invented. Switching branches off returns ordinary point mode and does not claim network counts.
- Default target 10, one public SSR discovery pass and 180-second budget; allowed ranges 1–100 results, 1–6 passes, 10–600 seconds. Source exhaustion, repeated pages, CAPTCHA and unavailable SSR can stop with a shortfall. Target is not pagination or full-city coverage.
- URL/DNS/redirect safety, request time/size limits, cancellation boundaries and public-only enrichment remain enforced. No account access, automatic messaging or Google writes were introduced.
- Imported helper module has different module-level `DEFAULTS` for its `Pipeline`, including 4.2 / 4, but this panel invokes its helper functions, **not** `Pipeline.run` or `filter_reason`; those defaults do not leak into `Reader`.
- Category and city fields in the results form remain explicit local view-only substring filters, separate from mandatory backend city verification.

## Offline verification commands

Run from `C:/Users/coolf/repustar-parser-panel`, with `PYTHONPATH` unset and `TMPDIR`, `TEMP`, `TMP` set to `C:/Users/coolf/AppData/Local/hermes/cache/scratch`.

```bash
env -u PYTHONPATH python -m unittest test_filter_toggles test_maps_reader test_agency_search test_search_coverage test_rejection_explanations test_network_seeds test_network_counts test_network_rating_mean -v
node --test frontend-filter-toggles-test.cjs frontend-dom-test.cjs frontend-agency-test.cjs frontend-test.cjs
env -u PYTHONPATH 'C:/Users/coolf/AppData/Local/hermes/hermes-agent/venv/Scripts/python.exe' verify_filter_toggles_browser.py
```

Browser verifier launches its own headless Chrome with no account profile, binds a real HTTP server to port 0, writes only a disposable scratch workspace, blocks external browser requests and injects an explicitly empty TESTONLY Maps source and empty dedup set. It verifies switches, disabled fields, reload, real POST + persisted GET readback, history, reset and preset. There are no fake company results or production searches. Cleanup stops the server and removes its workspace; only a scratch screenshot remains. It does not start or restart port 8766.
