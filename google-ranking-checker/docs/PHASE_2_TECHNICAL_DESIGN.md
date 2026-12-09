# Google Ranking Checker MVP — Phase 2 Technical Design Specification

**Workspace:** `D:\Local Ai Agents\google-ranking-checker`  
**Phase:** Phase 2 — Design Finalization & Scaffold Validation Only  
**Status:** Design Finalized (Updated with Phase 2 Corrections) *(No Phase 3 code implemented; no dependencies installed; no manifests modified)*

---

## 1. Purpose, MVP Scope & Hard Boundaries

This isolated application provides a manual, local-first Google organic rank checker fixed to **Jaipur, Rajasthan, India**.

### In Scope (MVP)
- Website URL input (target hostname, matched across exact host and subdomains with lookalike rejection).
- Target keyword input.
- Fixed location: `Jaipur, Rajasthan, India` (enforced server-side and locked in UI).
- Page-wise manual organic result URL input (explicit page number + multiline organic URLs + `Captured` / `Blocked` status per page; empty URL lists allowed on `Captured` pages).
- Deterministic local organic ranking position calculation using explicit supplied page numbers and **actual** supplied result URL counts per page.
- Matching ranking URL disclosure (plus page number and page-relative position).
- Clear result states: `Success` (`"success"`), `Not found` (`"not_found"`), and `Blocked` (`"blocked"`).
- Session-only recent checks in browser memory (lost on full page refresh).

### Explicitly Out of Scope (Prohibited)
- **No automated Google scraping** or headless browser SERP harvesting.
- **No third-party SERP APIs**, external HTTP requests, or outbound search requests.
- **No CAPTCHA / Turnstile / anti-bot bypass**.
- **No database** (never connect to `D:\Local Ai Agents\data\agent.db`; no SQLite files or migrations in MVP).
- **No ranking history persistence**, authentication, or Local AI Agent module imports.

---

## 2. Scaffold Validation & Dependency Compatibility Findings

Direct inspection of the Phase 1 scaffold in `D:\Local Ai Agents\google-ranking-checker` verified all existing files and workstation tools:

### Observed Scaffold & Host Environment
- **Host Python 3.11:** `D:\Python311\python.exe` -> `Python 3.11.9`
- **Host Node / npm:** `Node v20.19.6`, `npm 10.8.2`
- **Existing Backend Manifest (`backend/requirements.txt`):** `fastapi>=0.115.0`, `uvicorn>=0.30.0`, `pydantic>=2.0.0`, `pytest>=8.0.0`
- **Existing Frontend Manifest (`frontend/package.json`):** `next ^16.4.6`, `react ^19.3.1`, `react-dom ^19.3.1`, `@tailwindcss/postcss ^4.3.5`, `tailwindcss ^4.3.5`, `typescript ^5.7.0`, `@types/node ^20.19.0`, `@types/react ^19.3.0`, `@types/react-dom ^19.3.0`
- **Existing Config Files:** `.env.example` (backend `127.0.0.1:8001`, frontend `127.0.0.1:3001`, `CORS_ORIGINS=http://127.0.0.1:3001,http://localhost:3001`, currently lists `FIXED_LOCATION="Jaipur, Rajasthan"`), `pytest.ini` (`pythonpath = backend`, `testpaths = tests`), `tsconfig.json` (`strict: true`, `@/* -> ./src/*`), `next.config.ts`, `postcss.config.mjs`.

### Dependency & Config Findings (Resolved for Phase 3)
*(No manifests or `.env.example` were modified in Phase 2; apply listed updates upon Phase 3 approval.)*

| ID | Finding | Impact | Phase 3 Resolution |
| :--- | :--- | :--- | :--- |
| **DEP-01** | `backend/requirements.txt` omits `httpx` | FastAPI `TestClient` raises `RuntimeError` without `httpx` during API tests. | Add `httpx>=0.27.0` to `backend/requirements.txt` in Phase 3 for `TestClient` coverage. |
| **DEP-02** | `backend/requirements.txt` omits `pydantic-settings` / `python-dotenv` | Reading config shouldn't introduce unnecessary packages. | Use Python stdlib `os.environ` inside `backend/app/config.py` with safe defaults (`127.0.0.1:8001`, `"Jaipur, Rajasthan, India"`). Keep runtime deps minimal. |
| **DEP-03** | `frontend/package.json` omits `lucide-react` and test tooling (`"test"` script) | Component/form UI tests require a real React DOM test runner, while icons don't require an external library. | **Explicit Frontend Test Decision:** Use **Vitest + `@vitejs/plugin-react` + `jsdom` + `@testing-library/react` + `@testing-library/jest-dom`** (minimal React/Vite stack, no Playwright/Cypress/Jest bloat) for component & form behaviour tests (`npm test`). Keep icons as zero-dependency inline accessible SVGs. Add test devDependencies to `frontend/package.json` upon Phase 3 approval. |
| **DEP-04** | `.env.example` has `FIXED_LOCATION="Jaipur, Rajasthan"` | Phase 2 final decision fixes location string to `"Jaipur, Rajasthan, India"`. | Update `.env.example` `FIXED_LOCATION="Jaipur, Rajasthan, India"` at Phase 3 start. |
| **DEP-05** | Port isolation with Local AI Agent (`8000` / `3000`) | Concurrent local startup would collide on same ports. | Maintain `127.0.0.1:8001` (FastAPI) and `127.0.0.1:3001` (Next.js). |

---

## 3. Final Proposed Directory Structure (Fits Existing Scaffold)

```text
google-ranking-checker/
├── .env.example                        # Phase 3 update: FIXED_LOCATION="Jaipur, Rajasthan, India"
├── .gitignore
├── pytest.ini
├── README.md
├── docs/
│   ├── PHASE_2_TECHNICAL_DESIGN.md
│   └── UI_UX_SPECIFICATION.md
├── backend/
│   ├── requirements.txt                # Phase 3: add httpx>=0.27.0 for TestClient
│   ├── run.py                          # Phase 3: Uvicorn launcher (127.0.0.1:8001)
│   └── app/
│       ├── __init__.py
│       ├── config.py                   # Phase 3: stdlib os.getenv config + FIXED_LOCATION
│       ├── main.py                     # Phase 3: FastAPI app, 64 KiB body limit, strict localhost CORS
│       ├── api/
│       │   ├── __init__.py
│       │   └── routes.py               # Phase 3: GET /api/health, POST /api/rank-check
│       ├── core/
│       │   ├── __init__.py
│       │   ├── url_normalizer.py       # Phase 3: Hostname/subdomain normalization & /url?q= unwrap
│       │   └── ranking_engine.py       # Phase 3: Deterministic explicit-page rank calculation
│       └── schemas/
│           ├── __init__.py
│           └── ranking.py              # Phase 3: Strict ConfigDict(extra="forbid") Pydantic contracts
├── frontend/
│   ├── next.config.ts
│   ├── package.json                    # Phase 3: add minimal Vitest devDependencies & "test" script
│   ├── postcss.config.mjs
│   ├── tsconfig.json
│   ├── vitest.config.ts                # Phase 3: Vitest jsdom config
│   ├── vitest.setup.ts                 # Phase 3: Testing Library jest-dom setup
│   └── src/
│       ├── app/
│       │   ├── globals.css             # Phase 3: Tailwind CSS v4 dark-first ChatGPT-style tokens
│       │   ├── layout.tsx              # Phase 3: Root layout
│       │   └── page.tsx                # Phase 3: Renders RankCheckerShell
│       ├── components/
│       │   ├── RankCheckerShell.tsx    # Phase 3: Full-screen shell (sidebar + workspace)
│       │   ├── SidebarNav.tsx          # Phase 3: New Check, Recent Checks (session), Functions
│       │   ├── RankCheckForm.tsx       # Phase 3: Website URL, Keyword, Jaipur badge, Page inputs
│       │   ├── RankResultCard.tsx      # Phase 3: Inline Success / Not found / Blocked display
│       │   └── __tests__/
│       │       └── RankCheckerFlow.test.tsx # Phase 3: Component & form behaviour tests
│       └── lib/
│           ├── api.ts                  # Phase 3: fetch wrapper for POST /api/rank-check
│           └── types.ts                # Phase 3: TypeScript interfaces matching backend schemas
└── tests/
    ├── __init__.py
    ├── test_url_normalizer.py          # Phase 3
    ├── test_ranking_engine.py          # Phase 3
    └── test_api_rank_check.py          # Phase 3
```

---

## 4. API Contracts & Validation Rules

All Pydantic models must set `model_config = ConfigDict(extra="forbid")` to reject unexpected fields deterministically.

### 4.1 `GET /api/health`
- **Response (`200 OK`):**
  ```json
  {
    "status": "ok",
    "service": "google-ranking-checker",
    "fixed_location": "Jaipur, Rajasthan, India"
  }
  ```

### 4.2 `POST /api/rank-check`

#### Request Model: `RankCheckRequest`
| Field | Type | Constraints / Validation |
| :--- | :--- | :--- |
| `website_url` | `str` | Required, non-empty, `<= 2048` chars; parsed via `urlsplit`. Accepts valid `http://` or `https://` URLs (and schema-less bare hostnames if explicitly normalized to `https://` cleanly on parse, rejecting `javascript:`, `file://`, `data:`, credentials `user:pass@`, whitespace, or control chars). |
| `target_keyword` | `str` | Required, stripped non-empty, `1..200` chars. |
| `location` | `Literal["Jaipur, Rajasthan, India"]` | Defaults to `"Jaipur, Rajasthan, India"`. Any other value is rejected with `HTTP 422`. |
| `pages` | `list[SerpPageInput]` | Non-empty (`min_length=1`, `max_length=20`). (`exact_url` / `match_mode` removed — MVP uses **hostname matching including subdomains** only.) |

#### Sub-Model: `SerpPageInput`
| Field | Type | Constraints / Validation |
| :--- | :--- | :--- |
| `page_number` | `int` | `>= 1` and `<= 50`. Duplicate `page_number` across `pages` -> reject `HTTP 422`. |
| `status` | `Literal["captured", "blocked"]` | Explicit capture status for that SERP page. |
| `result_urls` | `list[str]` | **Empty list `[]` allowed on `"captured"` pages** (represents a captured SERP page with zero supplied organic results; range `0..100`). Non-empty items in a `"captured"` page must each validate as HTTP/HTTPS URLs (`HTTP 422` identifying page & line index on invalid lines). On `"blocked"` pages, `result_urls` is ignored / defaults to `[]`. |

#### Response Model: `RankCheckResponse`
| Field | Type | Description |
| :--- | :--- | :--- |
| `status` | `Literal["success", "not_found", "blocked"]` | Authoritative 3-state outcome. |
| `website_url` | `str` | Original submitted website URL. |
| `normalized_target_host` | `str` | Normalized base hostname used for matching (IDNA lowercase, `www.` stripped when apex alias). |
| `target_keyword` | `str` | Trimmed keyword checked. |
| `location` | `Literal["Jaipur, Rajasthan, India"]` | Always `"Jaipur, Rajasthan, India"`. |
| `matched` | `bool` | `True` when a matching organic URL was found on a captured page. |
| `matching_url` | `str \| None` | First/highest-ranking matching organic result URL. |
| `matched_page` | `int \| None` | Explicit `page_number` where first match appeared. |
| `position_on_page` | `int \| None` | 1-based index of the match within `matched_page`'s supplied `result_urls`. |
| `absolute_position` | `int \| None` | Exact 1-based SERP position **only when all pages `1..matched_page` are contiguous and `captured`**. Strictly `None` when any earlier page is `blocked` or omitted (`missing`). |
| `absolute_position_known` | `bool` | `True` iff `absolute_position` is exact without assuming missing/blocked page sizes. |
| `prior_blocked_pages` | `list[int]` | Sorted page numbers `< matched_page` (or all blocked pages if unmatched) marked `"blocked"`. |
| `missing_prior_pages` | `list[int]` | Sorted page numbers `< matched_page` (or before last evaluated page if unmatched) omitted from `pages`. |
| `total_pages_submitted` | `int` | Count of pages submitted. |
| `total_urls_evaluated` | `int` | Sum of actual supplied URLs across all `"captured"` pages (`never` inferred `10 * pages`). |
| `explanation` | `str` | Deterministic explanation of rank, matched status, and any blocked/missing page caveat. |
| `page_summaries` | `list[PageEvaluationSummary]` | Per-page breakdown (`page_number`, `status`, `url_count`, `start_position: int \| None`, `matched_indices: list[int]`). |

---

## 5. Deterministic Hostname Normalization & Ranking Algorithm

### 5.1 Hostname Matching Rules (Including Subdomains + Lookalike Rejection)
1. Validate every URL as `http://` or `https://` with no embedded `user:pass@` credentials and no control characters.
2. **Google `/url?q=` copy-link unwrapping:** If result URL host is `google.*` / `www.google.*` and path is `/url`, unwrap the `q` or `url` query parameter when it is a valid HTTP/HTTPS URL before matching.
3. **Hostname canonicalization:** Strip trailing `.`, lowercase, and encode/normalize via IDNA (Punycode) and DNS label validation (`1..63` chars per label).
4. **Target root/host normalization & subdomain matching:**
   - Compute `base_target = strip_leading_www(target_host)` (strips leading `"www."` only when `len(labels) >= 3` and not an IP literal).
   - Split both `base_target` and `result_host` into DNS labels: `target_labels`, `result_labels`.
   - **Match condition:** `len(result_labels) >= len(target_labels) and result_labels[-len(target_labels):] == target_labels`.
     - If target is `https://acme.in` (or `https://www.acme.in`), `base_target = "acme.in"` matches `acme.in`, `www.acme.in`, `blog.acme.in`, `jaipur.shop.acme.in`.
     - If target is a specific subdomain like `https://docs.acme.in`, it matches `docs.acme.in` and `v2.docs.acme.in` cleanly.
     - **Lookalike rejection:** `acme.in.evil.com` (`["acme","in","evil","com"]`), `notacme.in`, `myacme.in`, and `acme-in.com` fail DNS label-suffix equality cleanly and are **rejected**.
     - IP literals (if ever supplied) match strictly by exact equality (`candidate == target_host`), never subdomain suffix.

### 5.2 Explicit-Page Ranking Algorithm & Blocked/Missing Precedence (`core/ranking_engine.py`)

**Core Invariants:**
1. *Never assume 10 results per page.* Compute cumulative offsets strictly from actual supplied `len(result_urls)` counts on preceding captured pages.
2. *A matching result after an earlier `blocked` or missing page must return `status: "blocked"`, `matched: true`, `matched_page: M`, `position_on_page: pos`, `absolute_position: null`, `absolute_position_known: false`.*
3. *A matching result before a later `blocked` page returns `status: "success"`, `matched: true`, and its exact `absolute_position` (`absolute_position_known: true`).*
4. *An empty `Captured` page (`result_urls == []`) contributes `0` results, preserves contiguity, and does **not** set `blocked`.*

**Step-by-step Execution:**
1. Sort `pages` ascending by `page_number`.
2. Initialize `cumulative_count = 0`, `offset_known = True`, `prior_blocked_pages = []`, `missing_prior_pages = []`, `expected_page = 1`, `first_match = None`.
3. Loop through each `page` in sorted `pages`:
   - If `page.page_number > expected_page`:
     - Any omitted page(s) in `range(expected_page, page.page_number)` are recorded in `missing_prior_pages`.
     - If `first_match is None`, set `offset_known = False`.
   - Set `expected_page = page.page_number + 1`.
   - If `page.status == "blocked"`:
     - Record in `blocked_pages`. If `first_match is None`, set `offset_known = False` and append to `prior_blocked_pages`.
     - Append `PageEvaluationSummary(page_number=page.page_number, status="blocked", url_count=0, start_position=None, matched_indices=[])`.
     - Continue.
   - Else (`page.status == "captured"`):
     - `url_count = len(page.result_urls)`.
     - `start_pos = (cumulative_count + 1) if (offset_known and url_count > 0) else None`.
     - Scan `page.result_urls` (1-based `idx = 1..url_count`) using hostname+subdomain match; collect `matched_indices`.
     - If `first_match is None` and `matched_indices`:
       - `first_idx = matched_indices[0]`
       - `first_match = (page.page_number, first_idx, page.result_urls[first_idx - 1], offset_known, cumulative_count + first_idx if offset_known else None)`
     - `cumulative_count += url_count`.
4. **Final Outcome Matrix:**

| Condition | `status` | `matched` | `matched_page` | `position_on_page` | `absolute_position` | `absolute_position_known` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Match found & **no** earlier blocked/missing page *(even if a later page is `blocked`)* | `"success"` | `true` | `M` | `pos` | exact integer | `true` |
| Match found **after** >= 1 earlier `blocked` or missing page | **`"blocked"`** | `true` | `M` | `pos` | **`null`** | **`false`** |
| No match found & >= 1 `blocked` page *(or earlier missing page prevented complete Page 1..N coverage)* | `"blocked"` | `false` | `null` | `null` | `null` | `false` |
| No match found & contiguous `1..N` all `"captured"` *(including any `0`-URL captured pages)* | `"not_found"` | `false` | `null` | `null` | `null` | `false` |

---

## 6. Security & Runtime Constraints

- **Loopback-only binding:** FastAPI runs on `127.0.0.1:8001`; Next.js runs on `127.0.0.1:3001`.
- **CORS:** Strictly `http://127.0.0.1:3001` and `http://localhost:3001` (`allow_credentials=False`).
- **Payload limit:** FastAPI middleware enforces a `65536` byte (`64 KiB`) POST body limit (`HTTP 413`).
- **Zero outbound requests & zero persistence:** Pure in-memory deterministic calculation with no DB, no disk writes, and no network calls.

---

## 7. Phase 3 Test Strategy

### Backend (`pytest`)
1. `tests/test_url_normalizer.py`: HTTP/HTTPS parsing, bare host handling, `/url?q=` Google wrapper unwrapping, IDNA normalization, `www.` equivalence, subdomain inclusion (`blog.example.com`), lookalike rejection (`example.com.attacker.com`, `notexample.com`), credentials/bad scheme rejection.
2. `tests/test_ranking_engine.py`:
   - Match on Page 1 -> `status="success"`, exact `absolute_position`.
   - Match on Page 2 after Page 1 with variable counts (e.g., `0`, `4`, `13` URLs) -> exact cumulative position without assuming 10/page.
   - Empty `Captured` page (`result_urls=[]`) -> valid, `0` offset, preserves contiguity (`not_found` or subsequent `success`).
   - Match on Page 2 **after** Page 1 `"blocked"` -> `status="blocked"`, `matched=True`, `matched_page=2`, `position_on_page` exact, `absolute_position=None`, `absolute_position_known=False`.
   - Match on Page 3 **after** omitted Page 2 -> `status="blocked"`, `matched=True`, `matched_page=3`, `position_on_page` exact, `absolute_position=None`, `absolute_position_known=False`.
   - Match on Page 1 **before** later Page 2 `"blocked"` -> `status="success"`, exact `absolute_position`, `absolute_position_known=True`.
   - No match + blocked page -> `status="blocked"`, `matched=False`.
   - All contiguous captured pages, no match -> `status="not_found"`, `matched=False`.
3. `tests/test_api_rank_check.py`: `GET /api/health`, `POST /api/rank-check` 200/422/413, fixed `"Jaipur, Rajasthan, India"` enforcement, `extra="forbid"` (`422`), duplicate `page_number` (`422`), CORS check.

### Frontend (`Vitest + @testing-library/react + jsdom`)
- **Framework Decision:** Use **Vitest + `@testing-library/react` + `@testing-library/jest-dom` + `@vitejs/plugin-react` + `jsdom`** (`npm test` -> `vitest run`) alongside `npm run typecheck` (`tsc --noEmit`) and `npm run build` (`next build`).
- **Component & Form Behaviour Suite (`src/components/__tests__/RankCheckerFlow.test.tsx`):**
  - Verifies locked `"Jaipur, Rajasthan, India"` display, adding/removing pages, empty `Captured` page submission, `Captured`/`Blocked` toggling, inline validation messages, `Success` vs `Not found` vs `Blocked` (`matched: true, absolute_position: null`) rendering, `+ New Check` reset, and session-only `Recent Checks` sidebar behavior.
