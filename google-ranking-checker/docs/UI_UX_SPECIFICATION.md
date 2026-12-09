# Google Ranking Checker MVP — Phase 2 UI/UX Specification

**Workspace:** `D:\Local Ai Agents\google-ranking-checker`  
**Phase:** Phase 2 — Design Finalization Only *(Updated with Phase 2 Corrections; no UI code implemented yet)*

---

## 1. Visual System & Approved Layout Direction

The interface preserves the approved **full-screen ChatGPT-style dark-first layout** — dark neutral canvas, clean bordered cards, purple primary CTA accent, crisp semantic badges, and minimal distraction.

### Design Tokens (Tailwind CSS v4 / CSS Variables)
- **App Canvas:** `#0B0D12`
- **Sidebar / Elevated Surface:** `#11141C`
- **Card / Input Surface:** `#161A24`
- **Hover Surface:** `#1D2230`
- **Borders:** Subtle `#242938`, Strong `#343B50`
- **Primary Accent (Purple):** `#7047EB` (Hover `#5F37D6`, Highlight `#9D85F5`, Tint `rgba(112, 71, 235, 0.14)`)
- **Semantic State Colors:**
  - `Success`: Green (`#22C55E` text, `rgba(34, 197, 94, 0.12)` background)
  - `Not found`: Slate (`#94A3B8` text, `rgba(148, 163, 184, 0.12)` background)
  - `Blocked`: Amber (`#F59E0B` text, `rgba(245, 158, 11, 0.12)` background)
  - `Validation Error`: Red (`#EF4444`)
- **Text Hierarchy:** Primary `#F1F5F9`, Secondary `#94A3B8`, Muted `#64748B`

---

## 2. Full-Screen ChatGPT-Style Layout Architecture

```text
┌──────────────────────┬───────────────────────────────────────────────────────┐
│ LEFT SIDEBAR (~252px)│ TOP BAR (Compact Header)                              │
│                      │  Location: Jaipur, Rajasthan, India   Backend Status  │
│ [Brand] Rank Checker ├───────────────────────────────────────────────────────┤
│                      │                                                       │
│ [ + New Check ]      │  CENTRAL WORKSPACE (max-w-3xl centered, scrollable)   │
│                      │                                                       │
│ FUNCTIONS            │  1. Website URL & Target Keyword Inputs               │
│  • SERP Rank Check   │     + Locked "Jaipur, Rajasthan, India" badge         │
│  • Position Rules    │  2. Page-wise Multiline Organic Result URL Inputs     │
│                      │     - Page 1 [Captured / Blocked] + Multiline URLs    │
│ RECENT CHECKS        │       (empty Captured list permitted -> 0 results)    │
│ (Session Only)       │     - [+ Add Page]  (Page 2, Page 3, ...)             │
│  • "best dentist..." │  3. [ Check Ranking ] Primary Action + Validation     │
│    Jaipur · #3       │  4. INLINE RESULT DISPLAY (Appears directly below)    │
│  • "seo agency..."   │     - Success / Not found / Blocked status card       │
│    Blocked (P2 #3)   │     - Matching URL + exact OR page-relative position  │
│                      │     - Per-page evaluated count breakdown              │
│ [Session memory only]│                                                       │
└──────────────────────┴───────────────────────────────────────────────────────┘
```

### Responsive Behaviour
- **Desktop (`>= 1024px`):** Fixed left sidebar (`252px`), full-viewport (`h-screen`) container with independent vertical scroll inside the main workspace and inside `Recent Checks`.
- **Tablet / Mobile (`< 1024px`):** Sidebar collapses cleanly behind a top-left toggle drawer with backdrop overlay; zero horizontal overflow.

---

## 3. Section-by-Section UI & Interaction Specification

### 3.1 Left Sidebar (`SidebarNav.tsx`)
1. **Header:** Clean brand icon + `"Ranking Checker"` title + `"Jaipur MVP"`.
2. **Primary Action — `+ New Check`:**
   - Resets Website URL, Target Keyword, Page blocks (back to a single empty Page 1 `"Captured"`), validation errors, and active inline result.
   - Retains prior checks in `Recent Checks` for the current browser session.
3. **Functions Section (Simple, No Bloat):**
   - `SERP Rank Check`: Focuses/returns to the ranking form.
   - `Position Rules`: Toggles a compact inline explainer card summarizing hostname + subdomain matching, variable page counts, and blocked-page precedence rules.
4. **Recent Checks (Current Browser Session Only):**
   - Stored strictly in React in-memory state (`[]` on initial load or page reload; never written to SQLite, files, or `localStorage`).
   - Each entry displays: keyword snippet, target hostname, status pill (`#3`, `Not found`, `Blocked`, or `Blocked · P2 #3` when `matched && status === "blocked"`), and time.
   - Clicking an entry restores its inputs and inline result card into the central workspace.
   - Bottom note: `"Current browser session only · No ranking history saved"`.

### 3.2 Central Workspace (`RankCheckForm.tsx`)
1. **Target Website & Keyword Card:**
   - **Website URL input:** Text field (`placeholder="https://example.com"`), with concise note: `"Matches normalized target hostname including subdomains (lookalike domains rejected)."` *(No Exact URL toggle in MVP.)*
   - **Target Keyword input:** Text field (`placeholder="e.g. best web development company"`).
   - **Fixed Location pill (Read-only):** Map-pin icon + **`Jaipur, Rajasthan, India`** + `"Fixed Location"`. Cannot be edited.

2. **Page-Wise Multiline Organic Result Inputs:**
   - Starts with **Page 1** (`status="captured"`).
   - `+ Add Page` button appends the next sequential page (`Page 2`, `Page 3`, ...); editable `page_number` input (`>= 1`) with duplicate-page validation.
   - Each Page block contains:
     - **Page Number input** (`Page N`)
     - **Capture Status Segmented Toggle (`Captured` / `Blocked`):**
       - **`Captured`** (default): Multiline `<textarea>` (`rows={5}`) accepting 0 or more pasted organic URLs (one URL per line). Empty URL input is **permitted** on a `Captured` page and displays `"0 URLs · Captured with zero organic results"` — never assuming 10 results/page. Any non-empty malformed line triggers clear line-level validation (`HTTP 422` / inline check).
       - **`Blocked`**: Highlights the card with subtle amber styling, locks/hides URL entry for that page, and notes: `"Page marked Blocked (e.g. Google CAPTCHA or verification block). No URLs counted; later matches will return status Blocked with unknown absolute position."`
     - **Remove Page** button (shown when > 1 page block exists).

3. **Primary Action (`Check Ranking`):**
   - Submits validated payload to `POST /api/rank-check`, showing loading state cleanly and keeping form data intact.

### 3.3 Inline Result Display (`RankResultCard.tsx`)
Rendered inline below the form with `aria-live="polite"`:

1. **`status: "success"` (Green badge — `Success`):**
   - Displayed only when matched AND no earlier page was `blocked` or omitted (even if a *later* page was `blocked`).
   - Headline: **`Rank #{absolute_position}`**, sub-label: `Matched on Page {matched_page} · Position {position_on_page} on page · Jaipur, Rajasthan, India`.
   - Displays **Matching Ranking URL** (`matching_url`) and normalized target host (`normalized_target_host`).

2. **`status: "blocked"` AND `matched: true` (Amber badge — `Blocked` with Match Disclosure):**
   - Displayed whenever a match occurs **after** an earlier `blocked` or omitted (`missing`) page.
   - Headline badge: **`Blocked`**, paired cleanly with: **`Match Found on Page {matched_page} · Position {position_on_page} on page`**.
   - **Never renders a guessed or invented absolute rank** (`absolute_position` is `null` / `"Unknown — Earlier page(s) blocked or missing"`).
   - Displays **Matching Ranking URL** (`matching_url`), `normalized_target_host`, and explicit amber notice listing `prior_blocked_pages` / `missing_prior_pages`.

3. **`status: "blocked"` AND `matched: false` (Amber badge — `Blocked`):**
   - Headline: **`Blocked — Incomplete SERP Capture`**.
   - Lists blocked/missing page numbers and total URLs checked across any captured pages.

4. **`status: "not_found"` (Slate badge — `Not found`):**
   - Headline: **`Not found`**.
   - Sub-label: `"Target host did not appear among {total_urls_evaluated} supplied organic URL(s) across {total_pages_submitted} contiguous captured page(s) for Jaipur, Rajasthan, India."`

5. **Per-Page Evaluation Trace:**
   - Displays every page sorted by `page_number` with `status`, actual `url_count`, `start_position` range (when known) or `"Page-relative only"` / `"Blocked"`, and any matched index badge(s).

---

## 4. Component Testing Plan (Phase 3)

- Use **Vitest + `@testing-library/react` + `@testing-library/jest-dom` + `jsdom`** (`npm test` -> `vitest run`) to test:
  - Fixed `"Jaipur, Rajasthan, India"` rendering and lock state.
  - Adding/removing SERP pages, empty `Captured` page submission (`0` URLs), `Captured`/`Blocked` toggling, and inline invalid-URL feedback.
  - Inline result rendering for `Success` (exact rank), `Not found`, `Blocked` (`matched: false`), and `Blocked` with post-block match (`matched: true`, `absolute_position: null`, showing `Page M · Position K on page` without inventing rank).
  - `+ New Check` form reset and session-only `Recent Checks` sidebar selection.
