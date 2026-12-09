# Final Acceptance Testing Report — Bing Ranking Checker

**Project Root:** `D:\Local Ai Agents\google-ranking-checker`  
**Execution Date:** 2026-12-02  
**Live Endpoints Tested:** Frontend (`http://127.0.0.1:3001`, Next.js 16.4.6 production server) + Backend (`http://127.0.0.1:8001`, FastAPI/Uvicorn)  
**Automation Browser & Search Engine Verified:** Installed Microsoft Edge (`msedge.exe`, `headless=False`) + Microsoft Bing (`https://www.bing.com/search?q=...&mkt=en-IN&cc=IN&setlang=en`)  
**Application Code Modified During Acceptance Testing:** None (`0` files modified; no blocking functional defects observed)

---

## Executive Summary

- **Live End-to-End Acceptance Result:** **PASS (7 of 7 test cases passed)** against live Microsoft Bing in local non-headless Microsoft Edge via the Next.js chat UI.
- **Automated Regression Verification (Mocked / Offline):** **PASS** (`pytest`: `45 passed`, `vitest`: `4 passed`, `tsc --noEmit`: exit `0`).
- **Parent Project Isolation:** Verified untouched (`D:\Local Ai Agents` files outside `google-ranking-checker` unchanged).

---

## Part 1 — Live End-to-End Acceptance Tests (Real UI + FastAPI + Installed Microsoft Edge + Live Bing)

All live runs were executed through the Next.js UI at `http://127.0.0.1:3001` talking directly to the local FastAPI backend (`http://127.0.0.1:8001`), which launched local installed Microsoft Edge (`headless=False`) against Microsoft Bing.

### Summary Table (Live Runs)

| Case | Scenario | Website Input | Keyword Input | Max Pages | Run ID | State / Rank Status | Exact Observed Output | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **TC-01** | Known ranking | `https://www.tourism.rajasthan.gov.in` | `jaipur` | `3` | `run-115439-18a29d5b` | `completed` / `success` | **#1** (Page 1, Pos 1 of 9 URLs); `https://www.tourism.rajasthan.gov.in/jaipur.html`; Title: `Jaipur Tourism: Places to Visit, Sightseeing, Trip ... - Rajasthan Tourism` | **PASS** |
| **TC-02** | Different domain | `https://www.wikipedia.org` | `jaipur` | `3` | `run-115448-f4279566` | `completed` / `success` | **#2** (Page 1, Pos 2 of 5 URLs); `https://hi.wikipedia.org/wiki/%E0%A4%9C%E0%A4%AF%E0%A4%AA%E0%A5%81%E0%A4%B0`; Title: `जयपुर - विकिपीडिया` (`base_host`: `wikipedia.org`) | **PASS** |
| **TC-03** | Website unlikely to rank | `https://www.tourism.rajasthan.gov.in` | `quantum entanglement cryogenics calibration 7931` | `2` | `run-115455-b7746e90` | `completed` / `not_found` | `not_found` across 2 captured Bing pages (`10` URLs P1 + `10` URLs P2 = `20` extracted URLs) | **PASS** |
| **TC-04** | URL normalization (`non-www` + trailing slash) | `tourism.rajasthan.gov.in/` | `jaipur` | `3` | `run-115504-77f10ac5` | `completed` / `success` | Normalized host `tourism.rajasthan.gov.in`; **#1** (Page 1, Pos 1 of 5 URLs); `https://www.tourism.rajasthan.gov.in/jaipur.html` | **PASS** |
| **TC-05** | Repeated execution (repeat TC-01) | `https://www.tourism.rajasthan.gov.in` | `jaipur` | `3` | `run-115510-6b273e0b` | `completed` / `success` | **#1** (Page 1, Pos 1 of 5 URLs); Bing varied total Page 1 `li.b_algo` count (`5` vs `9` in TC-01) while match stayed #1 | **PASS** |
| **TC-06** | Active browser cancellation | `https://example-unlikely-domain-98123.example` | `jaipur` | `5` | `run-115555-46646fdf` | `cancelled` (`result=null`) | Headed `msedge.exe` processes observed: `before=1` -> `during=2` (`PIDs 14116, 18184`) -> `after=1`; UI returned `Ranking check was cancelled by user.` | **PASS** |
| **TC-07** | Evidence & JSON parity | Cases TC-01..TC-06 | — | — | All 6 runs above | Verified | All screenshot `<img>` elements rendered (`complete=true`, `naturalWidth > 0`), `GET .../screenshots/...` returned HTTP `200`, `result.json` matched UI exactly | **PASS** |

---

### Detailed Verification Notes by Requirement

#### 1. Sponsored Ad Exclusion & Organic Position Accuracy (`TC-01`, `TC-02`, `TC-03`)
- Visual inspection of [TC-01 Page 1 Bing Screenshot](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115439-18a29d5b/page-1.png) confirms:
  - Microsoft Bing rendered a `Sponsored` Hilton hotel card in the top hero area plus a `Sponsored` Tripadvisor hotel listing (`THE 10 BEST Cool & Unique Hotels in Jaipur 2026`) immediately above the first organic listing (`Rajasthan Tourism`).
  - Neither sponsored ad was counted. `Rajasthan Tourism` was accurately evaluated as **Organic Rank #1 (Page 1, Position #1)** out of `9` extracted organic results, excluding `Related searches` and `People also ask`.
- Visual inspection of [TC-03 Page 1 Bing Screenshot](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115455-b7746e90/page-1.png) confirms `10` clean organic results extracted on Page 1 (with bottom `Images` carousel excluded) and `10` on Page 2, yielding honest `not_found` (`20` URLs total).

#### 2. Subdomain Matching & URL Normalization (`TC-02`, `TC-04`)
- **TC-02 (`https://www.wikipedia.org` / `jaipur`):** Normalized target host `wikipedia.org` accurately matched `https://hi.wikipedia.org/wiki/%E0%A4%9C%E0%A4%AF%E0%A4%AA%E0%A5%81%E0%A4%B0` (`जयपुर - विकिपीडिया`) at **Organic Rank #2**, while Bing's English Wikipedia box sat inside the top Knowledge Entity hero container rather than `li.b_algo`.
- **TC-04 (`tourism.rajasthan.gov.in/` / `jaipur`):** Bare host with trailing slash without scheme/`www` normalized cleanly to `normalized_target_host = "tourism.rajasthan.gov.in"` and matched `https://www.tourism.rajasthan.gov.in/jaipur.html` at **Organic Rank #1**.

#### 3. Repeated Execution Comparison (`TC-01` vs `TC-05`)
- **TC-01 (`run-115439-18a29d5b`):** Extracted `9` `li.b_algo` organic results on Page 1; `tourism.rajasthan.gov.in` ranked `#1`.
- **TC-05 (`run-115510-6b273e0b`):** Extracted `5` `li.b_algo` organic results on Page 1; `tourism.rajasthan.gov.in` ranked `#1`.
- Demonstrates live non-cached Bing retrieval where Bing itself varied the total Page 1 `li.b_algo` count (`9` vs `5`) across requests while ranking calculation remained deterministic against the actually displayed results.

#### 4. Active Cancellation & Microsoft Edge Cleanup (`TC-06`)
- Before starting `TC-06`, Windows `Win32_Process` reported `1` pre-existing non-headless `msedge.exe` browser process (`before=1`).
- Clicking **Start Local Edge Bing Search** (`run_id=run-115555-46646fdf`) launched a second headed `msedge.exe` process (`during=2`; observed non-headless PIDs `[14116, 18184]`).
- Clicking **Cancel** in the UI during `"Scanning Bing results page 1..."` transitioned the run cleanly to `state="cancelled"` (`current_message="Cancelled by user."`), closed the automation Edge browser cleanly (`after=1`), and wrote `state="cancelled"` to [TC-06 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115555-46646fdf/result.json).

#### 5. Browser, Search Engine & No-Google Verification
- Every live run recorded `browser_name="Microsoft Edge"`, `headless=false`, `search_engine="Microsoft Bing"`, `market_params={"mkt": "en-IN", "cc": "IN", "setlang": "en"}`, and `search_url="https://www.bing.com/search?..."`.
- Captured screenshots show genuine Microsoft Bing search result pages (`bing.com/search`), and backend server logs showed zero Google navigation and zero unexpected exceptions.

#### 6. Evidence & Frontend Image Verification (`TC-07`)
- Verified all 5 completed live UI renders had `<img>` tags with `complete: true` and `naturalWidth > 0` (`1366x840` on `ranking-found.png`, `1351x2377` on `page-1.png`), `Open screenshot` URLs returned HTTP `200`, and on-disk `result.json` payloads matched the JSON/UI state for all 6 runs:
  - [TC-01 UI Screenshot](file:///C:/Users/Office/.gemini/antigravity/brain/0e1a2066-be40-4e6c-af53-d6d6105a064b/acceptance_tc01_ui.png) | [TC-01 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115439-18a29d5b/result.json)
  - [TC-02 UI Screenshot](file:///C:/Users/Office/.gemini/antigravity/brain/0e1a2066-be40-4e6c-af53-d6d6105a064b/acceptance_tc02_ui.png) | [TC-02 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115448-f4279566/result.json)
  - [TC-03 UI Screenshot](file:///C:/Users/Office/.gemini/antigravity/brain/0e1a2066-be40-4e6c-af53-d6d6105a064b/acceptance_tc03_ui.png) | [TC-03 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115455-b7746e90/result.json)
  - [TC-04 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115504-77f10ac5/result.json)
  - [TC-05 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115510-6b273e0b/result.json)
  - [TC-06 Cancel UI Screenshot](file:///C:/Users/Office/.gemini/antigravity/brain/0e1a2066-be40-4e6c-af53-d6d6105a064b/acceptance_tc06_cancel_ui.png) | [TC-06 result.json](file:///D:/Local%20Ai%20Agents/google-ranking-checker/data/ranking-reports/2026-12-02/run-115555-46646fdf/result.json)

---

## Part 2 — Mocked / Offline Automated Verification Suite

Executed after stopping live servers cleanly (distinct from live Edge + Bing tests above):

- **Backend (`pytest -v`):** **`45 passed in 2.25s`** (uses unit fixtures and mocked Playwright stubs for browser-free repeatability; verifies Bing URL rules, no Google navigation, `/ck/a` decoding, block detection, ranking engine, URL normalizer, and FastAPI lifecycle).
- **Frontend (`npx tsc --noEmit` & `npm test`):** TypeScript check exited **`0`**; Vitest (`RankCheckerFlow.test.tsx`) **`4 passed in 4.20s`** (uses `fetch` mocks).

---

## Part 3 — Logs & Parent Workspace Isolation

- **Server Logs Inspection:**
  - Backend Uvicorn log (`task-1543.log`, 87 lines) showed normal `200 OK` / `202 Accepted` responses for every run, `POST .../cancel` (`200 OK`), `GET .../screenshots/...` (`200 OK`), and clean `Automatic Bing ranking run cancelled` log for `TC-06`. Zero unhandled tracebacks or `500` errors.
  - Frontend Next.js log (`task-1544.log`) showed clean startup (`Ready in 401ms`) and zero runtime errors.
- **Parent Workspace Isolation:**
  - Inspected `D:\Local Ai Agents`: parent `backend`, `frontend`, `scripts`, `tests`, root docs, and `data` outside `google-ranking-checker` were not modified by Bing acceptance activities (`google-ranking-checker` remains completely isolated).

---

## Known Limitations

1. **Bing Knowledge Panel vs Standard Organic (`li.b_algo`):** For entity queries such as `jaipur`, Bing sometimes places `en.wikipedia.org` inside a Knowledge Entity hero box rather than an `ol#b_results > li.b_algo` organic item. Only genuine `li.b_algo` organic results are ranked (`TC-02` matched `hi.wikipedia.org` inside `li.b_algo`).
2. **Geographic Targeting Granularity:** Automatic Bing runs pass `mkt=en-IN`, `cc=IN`, and `setlang=en`, which apply India market targeting alongside the local host's IP/network context rather than deterministic city-level Jaipur coordinates. The UI and JSON results disclose this explicitly.
3. **SERP Count Variability:** As shown between `TC-01` (`9` organic results on Page 1) and `TC-04`/`TC-05` (`5` organic results on Page 1), Bing dynamically adjusts Page 1 result density across queries/sessions.
4. **Rate-Limiting / CAPTCHA Constraints:** No CAPTCHA-triggered query occurred during this acceptance run; if Bing serves a challenge page, the application records `state="blocked"` with `page-{N}-blocked.png` evidence and halts cleanly.
