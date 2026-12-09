# Microsoft Bing Browser Implementation Report

**Project Root:** `D:\Local Ai Agents\google-ranking-checker`  
**Primary Search Engine:** Microsoft Bing (`https://www.bing.com/search`)  
**Primary Automation Browser:** Installed Microsoft Edge (`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`, non-headless)

---

## 1. Summary of Google -> Bing Conversion

- Replaced the automatic ranking retrieval flow with a dedicated Microsoft Bing + installed Microsoft Edge implementation (`backend/app/core/bing_retriever.py`), switched `AutoRankRunManager` (`backend/app/core/run_manager.py`) to default to `run_local_bing_search`, added Bing `/ck/a` Base64 redirect decoding in `backend/app/core/url_normalizer.py`, enriched `AutoRankRunStatus` (`backend/app/schemas/ranking.py`) with Bing metadata (`search_engine`, `matched_title`, `search_url`, `market_params`, `location_notice`), and updated the ChatGPT-style Next.js frontend branding and workflow to **Bing Ranking Checker**.
- Preserved parent-workspace isolation (`D:\Local Ai Agents\google-ranking-checker` only), manual calculation endpoint (`POST /api/rank-check`) + UI `Manual Paste` fallback, and existing non-automatic modules cleanly without breaking backward-compatible API/test contracts.

## 2. Architecture Overview

- **Browser Utility Module (`backend/app/core/browser_utils.py`):** Centralizes installed Windows Edge (`find_installed_edge_path`) and Chrome (`find_installed_chrome_path`) detection, explicit no-fallback resolution (`resolve_browser_executable`), `BrowserNotAvailableError`, `RunCancelledError`, and `AutoRetrievalOutcome`.
- **Bing Retriever (`backend/app/core/bing_retriever.py`):**
  - Strictly enforces HTTPS navigation exclusively to `www.bing.com/search` or `bing.com/search` via `validate_bing_search_url`.
  - Launches locally installed Microsoft Edge (`headless=False`, `viewport=1366x840`, `locale="en-IN"`) via Playwright without stealth plugins, proxies, or CAPTCHA bypass.
  - Emits real-time stage updates (`starting_browser`, `opening_bing`, `scanning_page`, `website_found`, `saving_screenshot`, `blocked`, `returning_result`).
  - Extracts `#b_results li.b_algo` organic entries, decodes Bing `/ck/a?...&u=a1...` tracking wrappers cleanly via `decode_bing_redirect_url`, normalizes and deduplicates canonical URLs while preserving display order, matches hostname/subdomain via `is_hostname_match`, captures full-page and matched-viewport screenshots under `data/ranking-reports/{YYYY-MM-DD}/{run_id}/`, closes Edge in `finally:`, and delegates final rank calculation to `calculate_ranking`.
- **Run Manager & FastAPI Routes (`backend/app/core/run_manager.py`, `backend/app/api/routes.py`):** Single-flight background thread orchestration (`202 Accepted` on `POST /api/auto-rank-checks`, polling via `GET /api/auto-rank-checks/{run_id}`, cancellation via `POST /api/auto-rank-checks/{run_id}/cancel`, validated PNG serving via `GET /api/auto-rank-checks/{run_id}/screenshots/{filename}`).

## 3. Search Engine & Market / Location Handling

- **Query URL Builder (`build_bing_search_url`):**
  - Base endpoint: `https://www.bing.com/search`
  - Query parameters: `q=<exact normalized whitespace keyword>`, `mkt=en-IN`, `cc=IN`, `setlang=en`, plus `first=(page_number - 1) * 10 + 1` for Page 2+ (`first=11`, `first=21`, etc.).
- **Jaipur Location Honesty Rule:**
  - User keywords are **never** modified (e.g., `"jaipur"` is never silently appended).
  - Because Bing Web Search URL parameters (`mkt=en-IN`, `cc=IN`, `setlang=en`) provide country/market targeting rather than guaranteed city-level coordinates, the API (`location_notice`, `explanation`, `manual_capture_disclaimer`) and UI (`RankResultCard`, prompt text, Settings/About modals) explicitly state that India market parameters (`mkt=en-IN`, `cc=IN`, `setlang=en`) were applied via local Microsoft Edge and city-level Jaipur localization is not guaranteed.

## 4. Organic Extraction, `/ck/a` Unwrapping & Ad Exclusion

- **Container & Link Selector (`_DOM_EXTRACT_BING_ORGANIC_SCRIPT`):**
  - Scoped to `#b_results` -> `li.b_algo` -> visible `h2 a[href]`.
  - Excludes `li.b_ad`, `.b_ad`, `.b_adTop`, `.b_adBottom`, `.sb_add`, `.b_adSlug`, `li.b_ans` (instant answers / knowledge hero boxes), `li.b_rs` (related searches), `#b_context`, `#b_pole`, `[aria-label*="Ads" i]`, `[aria-label*="Sponsored" i]`, and cards containing explicit `"Ad"` / `"Sponsored"` text badges.
- **Bing Redirect Decoding (`decode_bing_redirect_url` in `backend/app/core/url_normalizer.py`):**
  - Decodes `/ck/a?!...&u=a1<urlsafe_b64>` redirect hrefs locally (zero network hops) by stripping the `a1` prefix, padding Base64 length to a multiple of 4, URL-safe decoding UTF-8, and validating `http`/`https` scheme and hostname.
- **Canonical Deduplication & Domain Matching:**
  - Filters Bing/Microsoft utility links (`bing.com`, `www.bing.com`, `go.microsoft.com`, `login.live.com`, etc.), normalizes URLs cleanly, deduplicates exact `canonical_url` within and across scanned pages while preserving first-seen display order, captures `matched_title` from the matched `li.b_algo h2 a` element, and verifies hostname/subdomain equality with `is_hostname_match` (rejecting lookalikes such as `jaipurcraft.in.fake.com`).

## 5. Browser Launch, Pagination & Error / CAPTCHA Handling

- **Browser Launch:** Uses `resolve_browser_executable("edge")` requiring `msedge.exe` with `headless=False`. Passing non-`edge` browser options raises `BrowserNotAvailableError` without silent browser switching.
- **Pagination:** Page 1 uses `build_bing_search_url(keyword, page_number=1)`. Subsequent pages inspect `a.sb_pagN, a[title='Next page'], a[aria-label='Next page']`, validate the target against `validate_bing_search_url`, click through or load `?first=...`, and stop cleanly if Bing shows no next page.
- **Block / Verification / Empty Handling (`detect_bing_block_or_error`):**
  - Detects `/ck/captcha`, `/challenge`, `challenges.cloudflare.com`, `login.live.com`, `#b_captcha`/Turnstile/Arkose iframes, and challenge phrases (`"verify you are human"`, `"unusual traffic"`, `"one last step"`, `"too many requests"`, etc.), captures `page-{N}-blocked.png`, emits `"blocked"`, and stops cleanly without bypass attempts.
  - Treats legitimate `"There are no results for"` / `"No results found for"` responses with 0 extracted organic URLs as `not_found` (`captured` empty page) rather than a false block.

## 6. Screenshot Evidence & Matched Title Display

- Unmatched scanned pages save `page-{N}.png` (full page).
- When matched, `run_local_bing_search` records `matched_title`, saves `page-{N}.png` (full page), scrolls the matching `li.b_algo` card to viewport center (`_SCROLL_TO_BING_HREF_SCRIPT`), and saves `ranking-found.png` (`kind="match_viewport"`).
- `RankResultCard.tsx` renders **Matched Result Title**, **Matching URL**, **Bing Query URL**, overall rank vs page position, transparent **Bing India market notice**, timestamp, tabbed screenshot previews, and an **Open screenshot** link.

## 7. Files Created or Modified

| Path | Role |
| --- | --- |
| `backend/app/core/browser_utils.py` | Shared Edge/Chrome executable detection, `BrowserNotAvailableError`, `RunCancelledError`, `AutoRetrievalOutcome` |
| `backend/app/core/bing_retriever.py` | Local headed Microsoft Edge + Microsoft Bing SERP retriever, ad exclusion, pagination, block detection, evidence capture |
| `backend/app/core/google_retriever.py` | Updated to import/re-export shared `browser_utils` helpers without changing legacy manual/compatibility exports |
| `backend/app/core/url_normalizer.py` | Added `decode_bing_redirect_url`, `_unwrap_bing_redirect`, and `unwrap_bing_redirect` support |
| `backend/app/core/ranking_engine.py` | Enabled `unwrap_bing_redirect=True` for manual result URL normalization |
| `backend/app/core/run_manager.py` | Switched default retriever to `run_local_bing_search` and persisted Bing metadata (`search_engine`, `matched_title`, `search_url`, `market_params`, `location_notice`) |
| `backend/app/schemas/ranking.py` | Updated `AUTO_TERMS_DISCLOSURE`, added `BING_DEFAULT_LOCATION_NOTICE`, added Bing fields on `AutoRankRunStatus` |
| `backend/app/api/routes.py` | Updated automatic endpoint docstrings for Microsoft Edge + Microsoft Bing |
| `frontend/src/lib/types.ts` | Added `search_engine`, `market_params`, `location_notice`, `search_url`, `matched_title` to TS models |
| `frontend/src/app/layout.tsx` | Updated page `<title>` and metadata to **Bing Ranking Checker** |
| `frontend/src/components/ChatSidebar.tsx` | Updated sidebar title to **Bing Ranking Checker** |
| `frontend/src/components/RankResultCard.tsx` | Added **Matched Result Title**, **Bing Query URL**, honest market notice, and Bing screenshot alt text |
| `frontend/src/components/RankCheckerShell.tsx` | Updated welcome copy, prompts, `Bing India (mkt=en-IN, cc=IN)` contextual bar, `Start Local Edge Bing Search` CTA, Settings & About modals |
| `tests/test_bing_retriever.py` | Unit + mocked Playwright + FastAPI lifecycle tests (URL builder, `/ck/a` decode, ad/utility filtering, Page 2 rank, no-Google assertion, block states) |
| `frontend/src/components/__tests__/RankCheckerFlow.test.tsx` | Updated UI test suite for **Bing Ranking Checker**, `Start Local Edge Bing Search`, and `Matched Result Title` |
| `README.md` | Updated overview for Bing Ranking Checker + Microsoft Edge |

## 8. Automated & Live Verification Results

### A. Deterministic Unit, Integration & Build Checks (Mocked / Offline)
- **Backend (`pytest -v`):** **`45 passed`** (including 5 new Bing-specific test functions in `tests/test_bing_retriever.py` verifying strict `www.bing.com` allowlist, zero `google.*` navigation, `/ck/a` Base64 decoding, canonical deduplication, Page 2 match with `matched_title`, and block/error detection).
- **Frontend (`vitest run`):** **`4 passed`** (`RankCheckerFlow.test.tsx`).
- **TypeScript & Production Build (`tsc --noEmit` & `next build`):** Compiled cleanly with exit code `0`.

### B. Live Local Microsoft Edge + Live Microsoft Bing Verification (Real Network SERP)
1. **Live Run 1 (`https://en.wikipedia.org`, keyword `jaipur`, Max Pages `3`):**
   - Run ID: `run-112716-a6e0a6a6`
   - Outcome: `completed`, `not_found` across 3 scanned Bing pages (16 extracted `li.b_algo` organic URLs).
   - Observed behavior in `page-1.png`: Microsoft Bing excluded all 4 top `"Sponsored"` travel ads (`Tripadvisor`, `Agoda`, `KAYAK`, `Online Reservations`) cleanly, rendered the `Jaipur` knowledge entity card with Wikipedia inside the hero box (`.b_ans`/entity card rather than standard `li.b_algo`), and extracted all 5 standard `li.b_algo` URLs on Page 1.
2. **Live Run 2 (`https://www.tourism.rajasthan.gov.in`, keyword `jaipur`, Max Pages `3`):**
   - Run ID: `run-114708-245a1a05`
   - Outcome: **`completed` / `Success`**
   - Observed Rank: **`Organic Rank #1`** (`Page 1 (#1)`, `9` organic URLs evaluated on Page 1; top KAYAK/hotel sponsored ads excluded).
   - **Matched Result Title:** `Jaipur Tourism: Places to Visit, Sightseeing, Trip ... - Rajasthan Tourism`
   - **Matching URL:** `https://www.tourism.rajasthan.gov.in/jaipur.html`
   - **Bing Query URL:** `https://www.bing.com/search?q=jaipur&mkt=en-IN&cc=IN&setlang=en`
   - **Saved Evidence (`data/ranking-reports/2026-12-02/run-114708-245a1a05/`):** `page-1.png`, `ranking-found.png` (centered directly on the Rajasthan Tourism `li.b_algo` result), and `result.json`.

## 9. Known Limitations & Operational Risks

- **SERP Layout Variance (Knowledge Panels vs `li.b_algo`):** Queries that trigger rich Bing Knowledge Entity panels (such as `jaipur` placing `Wikipedia` inside a hero card on certain Bing A/B layouts) may not classify that hero link as `li.b_algo`, while standard organic listings (`li.b_algo`) are extracted deterministically.
- **Geographic Precision:** Bing URL query parameters (`mkt=en-IN`, `cc=IN`, `setlang=en`) target India English results rather than deterministic city-level Jaipur coordinates. Local network IP context still influences Bing results.
- **Interactive / CAPTCHA Limits:** High request volume or anti-bot heuristics on Microsoft Bing can trigger `/ck/captcha` challenges. The application does not bypass CAPTCHAs and will pause cleanly with `blocked` status + screenshot evidence.

## 10. Parent Project Isolation Statement

All backend, frontend, test, environment, report, and documentation changes were made exclusively inside `D:\Local Ai Agents\google-ranking-checker`. Zero files, packages, databases, or configurations in the parent `D:\Local Ai Agents` application or Website Analyzer were modified.
