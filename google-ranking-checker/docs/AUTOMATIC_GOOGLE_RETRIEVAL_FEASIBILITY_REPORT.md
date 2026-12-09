# Automatic Google Organic Ranking Retrieval — Repository & Feasibility Assessment
## Google Ranking Checker (Isolated MVP)

- **Project Root:** `D:\Local Ai Agents\google-ranking-checker`
- **Target Fixed Location:** `Jaipur, Rajasthan, India`
- **Assessment Mode:** Read-only repository inspection + technical & policy feasibility analysis (zero application, API, database, or dependency modifications made).
- **Target Environment:** Local-first desktop deployment on Windows 11 Pro, CPU-only laptop hardware, strictly isolated from parent `D:\Local Ai Agents`.

---

## 1. Current Implementation Status (Observed Source Code)

Inspection of the actual codebase confirms that **no automatic Google retrieval exists today** — the application is intentionally 100% manual-capture and offline-deterministic:

- **Backend Ranking Engine (`backend/app/core/ranking_engine.py`):** Implements `calculate_ranking(request: RankCheckRequest) -> RankCheckResponse`, which computes 1-based organic positions strictly from user-supplied `pages` (`SerpPageInput` lists), honoring exact per-page counts, empty captured pages (`0` URLs), pre/post `blocked` page rules, omitted-page gaps, and lookalike-domain rejection. Zero network calls occur.
- **URL Normalizer (`backend/app/core/url_normalizer.py`):** Implements `normalize_url`, `normalize_hostname`, `strip_www_prefix`, `is_ip_literal`, `_unwrap_google_redirect` (unwrapping `google.*/url?q=...` copy-links), and `is_hostname_match` using pure stdlib (`ipaddress`, `posixpath`, `re`, `urllib.parse`). Performs zero DNS or HTTP I/O.
- **FastAPI Endpoints (`backend/app/api/routes.py`, `backend/app/schemas/ranking.py`):**
  - `GET /api/health`: returns service status and fixed location `"Jaipur, Rajasthan, India"`.
  - `POST /api/rank-check`: accepts `RankCheckRequest` (`website_url`, `target_keyword`, `location` literal `"Jaipur, Rajasthan, India"`, and `pages` `[1..20]`, each `page_number` `1..50` with `result_urls` `<= 100`), returning `RankCheckResponse` (`status: "success" | "not_found" | "blocked"`).
- **Security Controls (`backend/app/main.py`, `backend/app/config.py`):**
  - Pure ASGI `RequestBodyLimitMiddleware` enforcing a `65,536`-byte cap on headers and streamed/chunked payloads (`413`).
  - Strict loopback defaults (`127.0.0.1:8001` backend, `127.0.0.1:3001` frontend) with explicit CORS allowlist (`http://127.0.0.1:3001`, `http://localhost:3001`), stdlib `.env` parsing with process-env override, validated `BACKEND_PORT` (`1–65535`), and status-only operational logging.
- **Frontend Workflow (`frontend/src/components/RankCheckerShell.tsx`, `ChatSidebar.tsx`, `RankResultCard.tsx`, `frontend/src/lib/api.ts`):**
  - Image 1 conversational light UI with deterministic states (`awaiting_website` → `awaiting_keyword` → `awaiting_urls` → `confirm_or_add_page` → `submitting` → `completed`).
  - Client calls only `NEXT_PUBLIC_API_BASE_URL` (`http://127.0.0.1:8001`). Session memory only (`Recent Chats`), zero `localStorage` or database writes.
- **Dependencies & Tests:**
  - `backend/requirements.txt`: `fastapi>=0.115.0`, `uvicorn>=0.30.0`, `pydantic>=2.0.0`, `httpx>=0.27.0`, `pytest>=8.0.0` (plus `backend/requirements-dev.txt` with `pip-audit`). No Playwright, Selenium, BeautifulSoup, or Google SDKs are installed.
  - Existing tests: `34` Python `pytest` tests + `3` Vitest UI flow tests (`0` failures; zero Google network calls).

---

## 2. Existing Reusable Modules

The current architecture already cleanly isolates the ranking computation layer from how organic URLs are acquired, allowing an optional future retrieval adapter to plug in without rewriting ranking logic:

| Existing Module / Symbol | Role in Future Automatic Retrieval | Modification Needed? |
| --- | --- | --- |
| `backend/app/core/url_normalizer.py` (`normalize_url`, `is_hostname_match`, `_unwrap_google_redirect`) | Normalizes target website URL, unwraps Google `/url?q=` hrefs extracted from SERPs, enforces IDNA & lookalike domain boundaries | **None** (100% reusable as-is) |
| `backend/app/core/ranking_engine.py` (`calculate_ranking`, `RankingValidationError`) | Computes exact global & per-page rank, handles empty pages, `blocked`/CAPTCHA pages (`absolute_position: null`), and generates `RankCheckResponse` | **None** (100% reusable via `RankCheckRequest` DTO) |
| `backend/app/schemas/ranking.py` (`RankCheckRequest`, `SerpPageInput`, `RankCheckResponse`, `FIXED_LOCATION`) | Validates URLs, keywords, page sequences, and emits structured `success` / `not_found` / `blocked` output | **Minimal** (keep manual endpoint intact; add optional request/response fields or separate auto-check request schema if needed) |
| `backend/app/main.py` (`RequestBodyLimitMiddleware`, `CORSMiddleware`) | Protects local FastAPI server from malformed/oversized payloads and external-origin browser calls | **None** |
| `frontend/src/components/RankResultCard.tsx` & `RankCheckerShell.tsx` | Displays `Success` / `Not found` / `Blocked` rank badges, multi-match positions, and session `Recent Chats` | **Small UI extension** (only add mode trigger/status while retaining deterministic display and CAPTCHA blocked feedback) |

---

## 3. Retrieval Approaches Evaluated

All evaluations strictly exclude third-party SERP APIs, non-Google search engines, cloud-hosted dependencies, external LLMs, CAPTCHA bypass tools, proxy rotation, and stealth/fingerprint-spoofing libraries.

### Approach A1 — Direct Google Search Retrieval via Raw HTTP (`httpx` / `urllib`)
Sending `GET https://www.google.com/search?q=...` directly from Python without browser JavaScript execution.

- **Actual Google Organic Results:** **No (fails in practice).** Google made JavaScript execution mandatory for Web Search rendering (early 2025); raw HTTP clients without JS receive an empty placeholder, meta/JS challenge, or redirect/sorry block instead of rendered organic result DOM. Additionally, Google disabled `&num=100` in September 2025, enforcing 10-result pagination.
- **Location Support (`Jaipur, Rajasthan, India`):** Theoretically uses `gl=in`, `hl=en`, and `uule` base64 location encoding, but raw HTTP responses do not render SERPs cleanly.
- **Authentication:** None.
- **Cost & Quotas:** Free (direct network traffic only).
- **CAPTCHA & Blocking Risk:** **Severe (immediate block / challenge).**
- **Terms & Policy Restrictions:** Automated HTTP querying of Google Web Search violates Google's Terms of Service / Spam Policies (machine-generated traffic).
- **Technical Limitations:** Cannot execute Google's required JavaScript runtime.
- **Windows 11 CPU-Only Reliability:** **0% reliable — non-viable.**

---

### Approach A2 — Unattended Headless Local Browser (`Playwright` / `Selenium`, No Stealth/Proxies)
Launching headless Chromium locally on Windows 11, navigating to `https://www.google.com/search?q=...&gl=in&hl=en&uule=...`, executing JS, and parsing organic links from the DOM.

- **Actual Google Organic Results:** **Yes, when not challenged.** Executes full JS and sees real consumer Google Search DOM (`#search a` organic links, excluding ads/SGE blocks via careful CSS filtering).
- **Location Support (`Jaipur, Rajasthan, India`):** **Partial to High.** Combining `gl=in`, `hl=en`, and a canonical `uule` parameter targets `"Jaipur, Rajasthan, India"`; however, if the user's real local IP sits outside Jaipur or if personalization/login cookies leak, local-pack bias and subtle variations still occur. Disabling `&num=100` (Sept 2025) requires sequential pagination (`Page 1`, click `Next` / `&start=10`, `20`...) to reach deeper ranks.
- **Authentication:** None (anonymous incognito or persistent Chromium profile).
- **Cost & Quotas:** Free (local CPU/RAM only).
- **CAPTCHA & Blocking Risk:** **High.** Under project constraints (no stealth plugins, no residential proxy rotation, no CAPTCHA solving), stock headless Chromium signals (`navigator.webdriver`, TLS/headless artifacts, burst timing) are quickly escalated by Google SearchGuard to `/sorry/index` CAPTCHAs, rate limits, or degraded/altered SERP tiers.
- **Terms & Policy Restrictions:** Unattended automated scraping of `google.com` violates Google Search's Terms of Service against machine-generated queries.
- **Technical Limitations:** Fragile DOM selectors (`div#search`, `data-snc`, etc. shift frequently across Google UI rollouts); requires paginating 10 results at a time; RAM usage `~250–450 MB` per Chromium instance.
- **Windows 11 CPU-Only Reliability:** Runs smoothly technically (`Playwright` headless Chromium uses minimal CPU for single checks), **but reliability against Google blocking without evasion is low to intermittent (breaks as soon as CAPTCHA fires).**

---

### Approach B1 — Official Google Custom Search JSON API (Programmable Search Engine)
Google Cloud Custom Search JSON API (`customsearch.googleapis.com/customsearch/v1`).

- **Actual Google Organic Results:** **No — and API is sunsetting.** Returns Programmable Search Engine (`cx`) index results rather than live consumer `google.com` rankings (lacks consumer personalization, Local Pack ordering, and full live SERP parity).
- **Location Support:** **Country-level only (`gl=in`, `cr=countryIN`).** Does **not** provide reliable city-level (`Jaipur, Rajasthan, India`) rank parity.
- **Authentication:** Google Cloud API key + Programmable Search Engine ID (`cx`).
- **Cost & Quotas:** Historically `100` queries/day free, `$5 / 1,000` queries paid, capped at `10,000/day` and strictly **100 total results max** (`num <= 10`, `start <= 91`).
- **CAPTCHA & Blocking Risk:** None (API endpoint).
- **Terms & Policy Restrictions:** Governed by Google Cloud API terms; **officially closed to new sign-ups and scheduled for permanent shutdown on January 1, 2027** (Site Restricted JSON API already retired January 8, 2025).
- **Technical Limitations:** Cannot be provisioned cleanly for new greenfield applications; hard ceiling of 100 results; does not match `google.com` rankings.
- **Windows 11 CPU-Only Reliability:** **Blocked by deprecation/closure + ranking inaccuracy.**

---

### Approach B2 — Official Google Search Console (GSC) Search Analytics API
Querying verified property impression/click/average-position data (`searchanalytics.query`).

- **Actual Google Organic Results:** **No.** Returns historical *average position* aggregated per query/page over selected date ranges, **not** live SERPs or competitor result URLs.
- **Location Support:** **Country-level filter (`country: ind`) only** — no city-level (`Jaipur`) breakdown.
- **Authentication:** Google Cloud OAuth 2.0 consent (or service account) authorized as Verified Owner/User on the specific domain in Google Search Console.
- **Cost & Quotas:** Free API quota (standard Search Console API QPM/QPD limits).
- **CAPTCHA & Blocking Risk:** None (sanctioned Google API).
- **Terms & Policy Restrictions:** Fully compliant with Google ToS, restricted strictly to domains the user owns/has verified access to.
- **Technical Limitations:** 2–3 day reporting lag; long-tail queries omitted due to privacy thresholds; cannot inspect arbitrary client/competitor websites without owner OAuth authorization; cannot verify live `#N` SERP rank.
- **Windows 11 CPU-Only Reliability:** Technically reliable as a side metric for owned sites, **but fails the core requirement of live keyword organic rank retrieval.**

---

### Approach B3 — Vertex AI Search / Gemini Grounding with Google Search
Google's recommended replacements for Custom Search JSON API.

- **Actual Google Organic Results:** **No.** Vertex AI Search indexes customer-specified datasets/domains (up to 50 sites), not the open web; Gemini Grounding invokes a cloud LLM returning synthesized answers with grounding URLs rather than exact `#1..#N` organic Google SERP positions.
- **Location Support:** Limited / non-deterministic for city-level organic rank tracking.
- **Authentication & Cost:** Google Cloud Billing + Vertex AI / Gemini API keys (cloud paid usage).
- **Constraints Conflict:** Explicitly violates project constraints (**no cloud-hosted requirement**, **no external LLM requirement**).
- **Reliability Verdict:** **Disqualified under constraints and rank-accuracy criteria.**

---

### Approach C1 — Supervised Local Visible Browser Capture (User-Initiated + Hard Stop on CAPTCHA)
User triggers a single keyword check in the app; backend opens/uses a visible, non-stealth local Chromium session on Windows 11 (`gl=in`, `hl=en`, optional `uule` for Jaipur), captures visible organic links on Page 1 (and user-approved subsequent pages up to a safe cap), **immediately halts and marks `blocked` / hands the visible browser window to the user whenever Google presents a CAPTCHA or verification gate (never bypassing)**, and feeds extracted links directly into existing `calculate_ranking()`.

- **Actual Google Organic Results:** **Yes.** Renders genuine `google.com` / `google.co.in` organic DOM.
- **Location Support (`Jaipur, Rajasthan, India`):** **Best available (`gl=in&hl=en&uule=...`),** though still affected if local residential IP geolocation differs strongly or Google overrides `uule` with account/device context.
- **Authentication:** Optional / none (ephemeral browser profile or user's local session).
- **Cost & Quotas:** Free (100% local Playwright Chromium).
- **CAPTCHA & Blocking Risk:** **Moderate (substantially lower than headless bursts if human-paced per single query, yet non-zero).** Because CAPTCHA bypass and stealth plugins are forbidden, any `/sorry/index` challenge simply switches the run to `"blocked"` (preserving existing `Blocked` / partial-rank semantics cleanly!) or lets the user inspect/abort.
- **Terms & Policy Restrictions:** Even user-triggered local browser automation still interacts with `google.com` programmatically and sits in a policy gray/restricted zone if abused in volume; strictly one-off single-query pacing minimizes operational friction but does **not** grant explicit automated-query permission under Google ToS.
- **Technical Limitations:** Google DOM markup changes require periodic selector maintenance; `&num=100` removal means multi-page pagination is required past Top 10; Chromium adds `~150–250 MB` disk footprint for browser binaries and `~300 MB` RAM per check window.
- **Windows 11 CPU-Only Reliability:** **High mechanically** on CPU-only Windows 11 (`1–3s` page render per page); practical throughput limited to single-check human cadence.

---

### Approach C2 — Zero-Automation User Browser Assist (Localhost Bridge / Bookmarklet)
The user clicks a "Search in Google (Jaipur)" link generated by the app (`https://www.google.com/search?q=...&gl=in&hl=en&uule=...`) which opens Google in the user's normal desktop browser. After viewing the genuine page, a single local copy helper / bookmarklet extracts only the visible organic result URLs from the active page DOM and copies/posts them back to `POST /api/rank-check` on `127.0.0.1:8001` (or clipboard → chat composer).

- **Actual Google Organic Results:** **Yes (100% authentic human browser SERP).**
- **Location Support (`Jaipur, Rajasthan, India`):** **Yes (`uule` + `gl=in` + user's genuine local IP/location).**
- **Authentication:** None.
- **Cost & Quotas:** Free.
- **CAPTCHA & Blocking Risk:** **Minimal (normal human browser usage).** If a CAPTCHA ever appears, the human solves or aborts naturally in their browser with zero bypass logic.
- **Terms & Policy Restrictions:** **Cleanest compliance posture** — the user manually executes their own Google search in their own browser rather than having the backend script scrape `google.com`.
- **Technical Limitations:** Requires 1 manual browser click per page (`Page 1`, `Page 2`, etc.) rather than zero-click background collection; DOM selector extraction still depends on Google SERP HTML structure.
- **Windows 11 CPU-Only Reliability:** **Very High** (zero heavy headless browser processes spawned by Python backend; zero stealth fragility).

---

### Comparison Matrix

| Approach | Real Google Organic SERPs? | Jaipur Location Support | Auth / Cost | CAPTCHA Risk | ToS Compliance | Viability Under Constraints |
| --- | :---: | :---: | --- | :---: | :---: | :---: |
| **A1. Direct Raw HTTP (`httpx`)** | No (JS required) | Partial URL params | None / Free | Severe | Violates | **Not Viable** |
| **A2. Unattended Headless Browser (no stealth)** | Yes (until blocked) | `gl=in` + `uule` | None / Free | High | Restricted | **Fragile / Blocked Often** |
| **B1. Custom Search JSON API** | No (PSE subset, <=100) | Country only (`gl=in`) | Key / Paid past 100/d | None | Sunset Jan 1, 2027 | **Closed & Unsuitable** |
| **B2. Search Console API** | No (avg historical only) | Country only (`ind`) | Owner OAuth / Free | None | Compliant | **Wrong Data Model** |
| **B3. Vertex AI / Gemini Grounding** | No (LLM synthesis) | Limited | Cloud Billing | None | Compliant | **Disqualified (Cloud/LLM)** |
| **C1. Supervised Local Chromium + CAPTCHA Hard Stop** | Yes | `gl=in` + `uule` + local IP | None / Free | Moderate | Gray / Low-rate only | **Technically Viable (With Caveats)** |
| **C2. Human Browser Search + Local Link Extractor** | Yes (100% genuine) | `gl=in` + `uule` + local IP | None / Free | Minimal | High | **Most Reliable & Compliant** |

---

## 4. Recommended Architecture

Because **no official, ToS-sanctioned Google API provides live, city-specific (`Jaipur, Rajasthan, India`) arbitrary-keyword organic rank tracking** (Custom Search JSON API is closed and shutting down Jan 1, 2027; GSC API provides only historical owned-site averages; Gemini Grounding violates the no-external-LLM/local-first constraints), two realistic local-first options align with the system boundaries:

1. **Primary Technical Recommendation for Automated Single-Query Retrieval (Within Constraints) — Supervised Local Browser Retriever (`C1`):**
   - Implement an **isolated local retrieval service module** (`backend/app/core/google_retriever.py`) invoked only on explicit user action, using non-stealth **Playwright Chromium** on `127.0.0.1`.
   - Construct sanitized Google Search URLs targeting `Jaipur, Rajasthan, India` (`https://www.google.com/search?q=<kw>&gl=in&hl=en&uule=<jaipur_uule>` plus `&start=10`, `20` per page up to a strict configurable `max_pages` ceiling such as `3–5` pages).
   - **Strict Non-Bypass Rule:** Inspect loaded page URL and DOM (`/sorry/`, reCAPTCHA iframes, unusual-traffic banner) before extracting organic links. On ANY anti-bot gate, **abort automation immediately**, preserve already-captured earlier pages, mark the gated page `status="blocked"`, and run `calculate_ranking()` so prior pages can still yield `Success` or later pages transparently return `Blocked` (`absolute_position: null`).
   - Run browser automation behind an explicit lock (`single-flight` / max 1 concurrent Chromium session) to protect Windows 11 CPU-only RAM and avoid request bursts.
2. **Lowest-Risk Companion Fallback (`C2` — Preserved Alongside C1 & Manual Mode):**
   - Keep the existing deterministic **Manual Input Mode** and offer a one-click **"Open Google Search (Jaipur)"** link with `uule` pre-encoded + optional bookmarklet/paste helper, ensuring the tool remains 100% functional even if Google blocks automated Chromium on a user's network.

*(Architectural honesty note: Even with `C1`, completely unattended, high-volume, or guaranteed zero-CAPTCHA automatic retrieval from `google.com` is **not technically or legally achievable** without violating the project's explicit ban on third-party SERP providers, stealth/proxies, and CAPTCHA bypass.)*

---

## 5. Google Access & Policy Limitations

1. **Automated Queries Policy:** Google's Terms of Service and Web Search Spam Policies forbid sending automated queries without prior permission. High-frequency or headless batch scraping risks temporary IP throttling or `/sorry/index` CAPTCHAs on the user's home/office IP.
2. **2025 JavaScript Mandate & SearchGuard:** Google requires JS execution on SERPs; pure HTTP scraping is defunct.
3. **September 2025 Removal of `&num=100`:** Google only serves ~10 organic results per page. Checking positions `11–30` requires `2–3` sequential paginated requests, multiplying latency and CAPTCHA exposure per keyword.
4. **Custom Search JSON API Sunset:** Closed to new developers; permanent shutdown on **January 1, 2027**; previously hard-capped at `100` results (`start <= 91`) and did not reproduce live city-level `google.com` SERPs.
5. **Local Pack / AI Overviews DOM Variance:** Modern Google SERPs interleave AI Overviews, Featured Snippets, People Also Ask, Local 3-Pack, Sponsored Ads, and Video carousels; organic link extraction must explicitly filter non-organic containers so ads and carousels are never miscounted as organic rank `#1`.

---

## 6. Required Dependencies (If Supervised Browser Retrieval C1 Were Approved)

To remain strictly local-first and compatible with Windows 11 CPU-only hardware (keeping `backend/requirements.txt` free of heavy ML or scraping SaaS SDKs):

- **Playwright for Python (`playwright`) + Chromium browser binary** (~150–250 MB local cache via `playwright install chromium`) — handles real JS execution without stealth/evasion plugins; page organic URLs extracted directly inside Chromium via deterministic `page.evaluate(...)` DOM query (eliminating needing `beautifulsoup4`/`lxml`).
- **Location Encoding (`uule`) & URL Construction:** Implemented in ~20 lines of pure **Python stdlib** (`base64`, `urllib.parse.urlencode`) — zero external dependencies.
- **No external services, no headless-evasion plugins (`playwright-stealth`), no `curl-cffi`, no CAPTCHA solvers, and no database drivers required.**

*(Note: Frontend `package.json` requires zero new packages.)*

---

## 7. API & Data-Flow Proposal

Preserve `POST /api/rank-check` unchanged for existing manual and tested callers, and add an explicit opt-in automatic endpoint (or mode):

1. **Endpoint:** `POST /api/rank-check/auto`
   - **Request Schema (`AutoRankCheckRequest`):**
     - `website_url: str` (`1..2048` chars, validated via `normalize_url(..., allow_bare_host=True)`)
     - `target_keyword: str` (`1..200` chars)
     - `location: Literal["Jaipur, Rajasthan, India"] = "Jaipur, Rajasthan, India"`
     - `max_pages: int = Field(default=2, ge=1, le=5)` *(tight cap on live automated pagination to respect local resources and anti-bot limits)*
2. **Backend Execution Flow (`rank_check_auto`):**
   1. Validate `website_url` and `target_keyword` cleanly before launching Chromium (fail fast `422`).
   2. Acquire single-flight async lock (reject concurrent overload `429` or queue briefly with short timeout).
   3. For `page_num = 1 .. max_pages`:
      - Navigate non-stealth Chromium (`gl=in`, `hl=en`, `uule` for `"Jaipur, Rajasthan, India"`, `start=(page_num-1)*10`) with strict per-page timeout (e.g., `15s`).
      - Check `/sorry/` URL pattern or CAPTCHA DOM markers:
        - If blocked -> record `SerpPageInput(page_number=page_num, status="blocked", result_urls=[])` and **stop pagination immediately** (never attempt bypass).
      - Else wait cleanly for organic `#search` container (`5s` selector wait), extract top-level organic result URLs only (excluding Google Ads, internal `/search?` links, maps/shopping cards), filter/unwrap via `_unwrap_google_redirect`, and record `SerpPageInput(page_number=page_num, status="captured", result_urls=urls)`.
      - Wait clean short human-like interval (`>= 2s`) before paginating to next page unless a match on `website_url` was already found cleanly (early stop on match saves requests and avoids extra CAPTCHA risk!).
   4. Pass collected `pages` straight into **existing deterministic `calculate_ranking(RankCheckRequest(...))`**.
   5. Return **exact existing `RankCheckResponse`** (adding only accurate `explanation` context distinguishing automated local capture vs blocked cutoff).
3. **Frontend Integration (`RankCheckerShell.tsx`):**
   - Keep the Image 1 conversational flow as primary interface:
     - When user enters Website URL + Target Keyword, allow choosing either **"Check Automatically (Google Jaipur)"** (`POST /api/rank-check/auto`) or **"Paste Manual Results"** (`POST /api/rank-check`).
     - If backend returns `status: "blocked"`, surface clear message instructing the user that Google requested verification and offering seamless fallback to paste manual results from their desktop browser without losing their target URL/keyword.

---

## 8. Security Considerations

1. **Zero SSRF / Navigation Restriction:** Unlike generic URL fetchers, the headless browser **must ONLY navigate to allowlisted Google Search hosts** (`https://www.google.com/search?...` or `https://www.google.co.in/search?...`); it must **never navigate to or fetch** the user's `website_url` or any returned third-party result URLs.
2. **Strict DOM Output Sanitization:** Every `href` extracted from Google's DOM must pass through `url_normalizer.normalize_url(..., allow_bare_host=False, unwrap_google_redirect=True)` before entering `calculate_ranking`, rejecting `javascript:`, `data:`, `file:`, credentials, and oversized strings.
3. **Process & Resource Caps:** Single-flight concurrency lock + strict total execution timeout (e.g., `45s` max) + `browser.close()` in `try/finally` guarantees zero leaked Chromium zombies on Windows 11.
4. **No Evasion / Privacy:** Zero stored Google cookies/credentials required in default ephemeral context; request logs record only status/page counts, never full queries or user URLs if privacy mode is enabled.
5. **Preserve Existing Protections:** `RequestBodyLimitMiddleware` (`65,536` bytes), CORS loopback allowlist, and `127.0.0.1`-only binding remain untouched.

---

## 9. Implementation Phases (If Approved Later)

- **Phase A — Location URL Builder & Organic DOM Parser:** Build `uule` encoder + strict pure-Python DOM extraction unit tests against saved static sanitized Google SERP HTML fixtures (offline `pytest`, zero live requests).
- **Phase B — Supervised Local Playwright Retriever (`C1`):** Add `google_retriever.py` with allowlisted navigation, `/sorry/` CAPTCHA detector (immediate stop, zero bypass), early-stop-on-match optimization, resource/timeout guards, and mocked Playwright integration tests.
- **Phase C — Endpoint & UI Wiring:** Add `POST /api/rank-check/auto` reusing `calculate_ranking()` + minimal Image 1 chat option (`Auto Check (Jaipur)` with graceful fallback to manual paste when Google blocks).
- **Phase D — Verification & Hardening:** Verify isolated test suite, live loopback checks on Windows 11, memory/CPU footprint, and updated user disclaimers.

---

## 10. Known Blockers

1. **Mandatory CAPTCHA Escalation Without Evasion (`Critical Operational Blocker`):** Without proxies, stealth patches, or CAPTCHA solving (all properly forbidden by policy and project rules), Google can block automated local Chromium queries at any time with `/sorry/index` challenges—especially across repeated checks from one residential/office Windows 11 IP. Automatic retrieval **cannot guarantee 100% completion rate**.
2. **Google Search Terms of Service:** Automated querying of `google.com` conflicts with Google's Automated Queries policy; continuous or scheduled rank checking from local IPs risks temporary IP blocking across even manual searches on that network.
3. **Absence of Any Official Viable Google SERP API:** Custom Search JSON API is closed and sunsetting Jan 1, 2027 (and lacks `google.com` Jaipur parity); GSC API lacks non-owned domains and live SERPs; Vertex/Gemini APIs require cloud/LLM dependencies and don't return ranked `#1..N` URL lists.
4. **Google SERP DOM Drift & `&num=100` Removal:** Removing `&num=100` enforces 10 results per page (increasing latency and block probability past page 1), while AI Overviews and SERP layout experiments require ongoing maintenance of organic link CSS selectors to prevent false ranking counts.
5. **Local Geo-IP Override:** Google sometimes prioritizes actual broadband/ISP IP location over `uule` parameters, which can cause subtle rank variance when testing `"Jaipur, Rajasthan, India"` from a non-Jaipur ISP.
