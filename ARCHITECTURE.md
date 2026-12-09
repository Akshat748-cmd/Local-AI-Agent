# System Architecture

The Local-First Personal AI Agent is designed as a single-user, localhost-only desktop web application with strict separation between LLM planning and deterministic tool execution.

---

## 1. High-Level Components

```text
Next.js 16 Dashboard (127.0.0.1:3000)
   ├── Projects (/projects, /projects/[projectId]), Overview (/), Chat (/chat),
   │   Website Analyzer (/website-analyzer), Documents (/files), Workspaces (/tasks),
   │   Approvals (/approvals), Tools (/tools), History (/activity), Settings (/settings)
   ▼ HTTP JSON over localhost
FastAPI Backend (127.0.0.1:8000)
   ├── Projects & Crawler (ProjectStore, CrawlManager, WebsiteCrawler) ──► SQLite (projects, crawl_sessions, crawled_pages, crawled_pages_fts)
   ├── Chat Service (ChatStore + OllamaClient) ──► Ollama API (127.0.0.1:11434, qwen3:1.7b)
   ├── AgentPlanner ─────────────────────────────► Structured JSON Plan + Risk Classification
   ├── TaskManager ──────────────────────────────► SQLite (data/agent.db, WAL + FK enabled)
   ├── WebsiteAnalyzerService + WebsiteAnalysisStore
   └── ToolExecutor (Approval Gate)
          ├── web.fetch_page        (WebPageFetcher + SSRF/DNS Pinning)
          ├── workspace.list_dir    (WorkspaceTools)
          ├── workspace.read_file   (WorkspaceTools)
          └── notes.save_summary    (NotesTools -> data/notes/)
```

---

## 2. Backend Layers (`backend/app/`)

- **Application Entrypoint (`app/main.py`, `app/api/router.py`)**: Creates the FastAPI app, enforces request payload size limits, runs startup recovery for interrupted tasks, and mounts all `/api` routers.
- **Configuration (`app/config/settings.py`)**: Pydantic settings binding backend to `127.0.0.1:8000`, Ollama to `127.0.0.1:11434` (`qwen3:1.7b`), `data_dir` to `<repo-root>/data`, `workspace_root` to `<repo-root>`, `notes_subdir` to `data/notes`, and `database_path` to `<repo-root>/data/agent.db` (all overridable via `.env`).
- **LLM Client (`app/llm/ollama_client.py`)**: Async HTTP client using `httpx` with bounded context windows (`chat_context_max_messages=10`, `chat_context_max_chars=12000`) and live health checks (`/api/tags`).
- **Chat Persistence (`app/core/chat_store.py`)**: Manages conversation threads and persisted chat messages in SQLite.
- **Planner (`app/core/planner.py`)**: Prompts Ollama (`AgentPlanner`) to generate schema-validated execution plans against `REGISTERED_TOOLS` (`app/tools/registry.py`). Any unsupported or disabled tool causes planning rejection or requires review rather than silent execution.
- **Task Manager (`app/core/task_manager.py`)**: `TaskManager` computes canonical `plan_hash`, manages state transitions (`DRAFT`, `PLANNING`, `PLANNED`, `NEEDS_CLARIFICATION`, `AWAITING_APPROVAL`, `NEEDS_REVIEW`, `APPROVED`, `REJECTED`, `EXECUTING`, `COMPLETED`, `FAILED`, `CANCELLED`), and recovers interrupted `EXECUTING` tasks into `NEEDS_REVIEW` + `INVALIDATED` approval on startup.
- **Tool Execution Engine (`app/core/executor.py`)**:
  - `ToolExecutor` verifies `status == APPROVED`, `approval_status == APPROVED`, matching `plan_version`, matching `plan_hash`, and exact `step_arguments`.
  - Executes approved steps sequentially and prevents duplicate step execution within an execution run.
  - Notes on execution semantics: approved steps bind to **static pre-approved arguments** (`plan_hash`); earlier step outputs are stored in `step_execution_results` and rendered in the UI, rather than dynamically interpolated into subsequent step arguments at runtime.
- **Projects & Multi-Page Crawler (`app/core/project_store.py`, `app/core/website_crawler.py`, `app/core/crawl_manager.py`, `app/schemas/projects.py`, `app/schemas/crawls.py`)**: `ProjectStore` manages business website projects, enforces active `root_domain` uniqueness (HTTP 409), and provides strict `project_id` isolation. `CrawlManager` launches single-per-project background `asyncio` crawl jobs (409 on concurrent crawl, startup recovery to `interrupted`) executed by `WebsiteCrawler` (SSRF-safe `robots.txt` + XML sitemap + priority-ordered BFS via `WebPageFetcher`, `url_scope.py`, `website_extractors.py`, and `compute_seo_metrics`, without calling the LLM).
- **Website Intelligence (`app/core/website_analyzer.py`, `app/core/website_extractors.py`, `app/core/website_store.py`, `app/core/business_profile_store.py`, `app/core/url_scope.py`)**:
  - Deterministic HTML/SEO/contact/social/tech-stack extraction paired with local Ollama post-processing (`WebsiteAnalyzerService`) and persisted domain intelligence (`WebsiteAnalysisStore`, `BusinessProfileStore`).
  - Domain canonicalization and scope policy utilities live in `app/core/url_scope.py`.
- **Tools (`app/tools/registry.py`, `app/tools/web_fetch.py`, `app/tools/workspace_tools.py`, `app/tools/notes_tools.py`)**:
  - Enabled executable tools: `web.fetch_page`, `workspace.list_dir`, `workspace.read_file`, `notes.save_summary`.
  - Non-executable disabled tools (`executable=False`): `workspace.write_file`, `system.run_command`.
- **SQLite Persistence (`app/database/engine.py`, `app/database/models.py`, `app/database/backup.py`, `app/database/cleanup_demo.py`, `app/core/backup_scheduler.py`, `app/schemas/backups.py`)**:
  - `BackupScheduler` checks on startup (non-blocking thread) and every 6 hours, creating `agent-YYYYMMDD-HHMMSS.db` backups via `sqlite3.Connection.backup()`, verifying `PRAGMA integrity_check`, pruning beyond `BACKUP_KEEP_COUNT`, and optionally mirroring to `BACKUP_COPY_DIR`.
  - SQLAlchemy 2 models covering core agent persistence (`schema_migrations`, `conversations`, `messages`, `tasks`, `plan_versions`, `plan_steps`, `approvals`, `execution_runs`, `step_execution_results`, `task_events`, `execution_logs`, `artifacts`), marketing projects, and Website Intelligence persistence:
    - `projects` — Business website projects (`project_id` PK, `name`, `website_url`, `root_domain`, `description`, `status` [`active` | `archived`], `created_at`, `updated_at`), with a partial unique index enforcing unique `root_domain` across `active` projects.
    - `website_analyses` — Persisted single-page/crawl Website Intelligence extractions, SEO metrics, and local AI analysis reports linked to `tasks`, `crawl_sessions`, and nullable `project_id` (FK `projects.project_id`, `ON DELETE CASCADE`).
    - `business_profiles` — Project- and domain-keyed (`UNIQUE(project_id, root_domain)`) persistent business intelligence profiles with nullable `project_id` (FK `projects.project_id`, `ON DELETE CASCADE`) tracking company identity, USPs, products/services, brand identity, contacts, social links, and tech stack across runs.
    - `crawl_sessions` — Multi-page website crawl session metadata, configuration (`max_pages`, `max_depth`, `use_sitemap`), progress counters, nullable `task_id`, nullable `project_id` (FK `projects.project_id`, `ON DELETE CASCADE`), and aggregated `summary_json` (emails, phones, addresses, social profiles, important pages, logo URL).
    - `crawled_pages` — Individual pages fetched or evaluated during a `crawl_sessions` run (`UNIQUE(crawl_id, canonical_url)`), storing `project_id`, `meta_description`, `word_count`, `language`, `page_text` (capped at 100 KB), `extracted_data_json`, `seo_metrics_json`, and `content_hash`.
    - `crawled_pages_fts` — SQLite FTS5 virtual table (`page_id UNINDEXED, project_id UNINDEXED, title, page_text`) populated on page insert when FTS5 is available. Since schema v7 the `page_text` column of the index holds the page's **main content** (`main_text`, boilerplate removed), falling back to the raw text for older rows.
    - Crawl data quality (schema v7, `app/core/crawl_enrichment.py`): each crawled page also stores `main_text` / `main_word_count` (trafilatura with a rule-based fallback; nav/header/footer/aside/forms/cookie banners removed, then lines repeated on >60% of pages stripped after the crawl), `canonical_url_declared`, `robots_meta`, `noindex`, `nofollow` (meta robots + `X-Robots-Tag`), `inlinks_count` / `outlinks_count` (content links only, nav/header/footer excluded), plus `links_json` / `images_json`. Pages declaring a different in-scope canonical are saved as `canonical_duplicate`, are not counted toward `max_pages`, and their canonical URL is enqueued. For non-own sites, links on `nofollow` pages are not followed.
    - `page_links` — Link edges per crawled page (`from_page_id`, canonical `to_url`, `anchor_text`, `is_internal`, `rel_nofollow`, `position` = nav | header | footer | main | other).
    - `page_images` — Images referenced by crawled pages (not downloaded): `src`, `alt`, `width`/`height`, `in_main_content`, `is_logo`, and `source_page_type` (`case_studies` / `products` for showcase pages). Tracking pixels, data URIs, SVG/ICO icons and images under 100 px are skipped.
    - Phase 2.5 analysis (schema v8; `app/core/brand_kit.py`, `app/core/tech_detect.py`, `app/core/keyword_map.py`, run by `app/core/crawl_analysis.py` at the end of every completed crawl): `crawled_pages.head_assets_json` keeps compact per-page assets (head link/meta tags, script src/ids, marker-matching inline scripts, URL flags and colour/font statistics extracted from inline CSS — raw CSS is not stored); results are stored in `crawl_sessions.brand_kit_json`, `tech_json` and `keywords_json`. No LLM and no external CSS/API calls.
    - `crawl_sessions.links_summary_json` — Computed after a completed crawl: broken internal links (up to 150 uncrawled targets probed with SSRF-safe HEAD/GET, plus crawled pages that failed with 4xx/5xx), orphan pages, top linked pages, pages without internal content links, and a coverage note.
    - `crawled_pages` — Individual pages fetched or evaluated during a `crawl_sessions` run, keyed by `(crawl_id, canonical_url)`.
    - `website_findings` — Normalized, source-page-linked Website Intelligence findings with section, category, evidence, confidence, and basis (`observed` / `inferred`).
  - Configures SQLite `WAL` mode, `foreign_keys=ON`, and busy timeout on every connection, plus safe online backup/restore via `sqlite3.Connection.backup()`.

---

## 3. Core API Surface (`/api` via `app/api/router.py`)

- **Health & System (`app/api/health.py`, `app/api/backups.py`)**:
  - `GET /api/health`, `GET /api/system/status`
  - `GET /api/backups` — List available SQLite backups, last status, and next scheduled backup time
  - `POST /api/backups` — Trigger an immediate backup (`409` if one is already running)
- **Projects & Crawls (`app/api/projects.py`, `app/api/crawls.py`)**:
  - `POST /api/projects` — Create an active business website project (`201`, `409` on duplicate active domain, `422` on invalid/local/IP URL)
  - `GET /api/projects` — List projects newest first (supports `?status=active|archived` and `?limit=`)
  - `GET /api/projects/{project_id}` — Retrieve a single project (`404` if not found)
  - `PATCH /api/projects/{project_id}` — Update `name`, `description`, or `status` (`400` if `website_url` change is attempted)
  - `DELETE /api/projects/{project_id}` — Soft-delete (archive) a project (`204`)
  - `POST /api/projects/{project_id}/crawls` — Start a background website crawl (`202`, `409` if already running/queued)
  - `GET /api/projects/{project_id}/crawls` — List crawl sessions for the project newest first
  - `GET /api/projects/{project_id}/crawls/{crawl_id}` — Get crawl session progress and site summary (`404` across projects)
  - `POST /api/projects/{project_id}/crawls/{crawl_id}/cancel` — Cancel an active/queued crawl
  - `GET /api/projects/{project_id}/crawls/{crawl_id}/pages` — Paginated crawled page list (`limit` ≤ 500, default 100; `offset`; filterable by `status`; `q` searches URL/title)
  - `GET /api/projects/{project_id}/crawls/{crawl_id}/export?format=csv|json&what=pages|links|images` — Download crawl data (CSV pages omit `main_text`; JSON includes it)
  - `GET /api/projects/{project_id}/crawls/{crawl_id}/brand-kit` — Brand colours (with neutrals), fonts, logo, favicon and theme colour
  - `GET /api/projects/{project_id}/crawls/{crawl_id}/tech` — Detected CMS / analytics / ad pixels / chat tools with IDs and marketing insights
  - `GET /api/projects/{project_id}/crawls/{crawl_id}/keywords` — Keyword + topic map (TF-IDF n-grams over main content, primary keyword per page, topic clusters, local terms, cannibalisation; `search_volume` is always `null` until a data source is connected)
  - `POST /api/projects/{project_id}/crawls/{crawl_id}/analyze` — Re-run the three analyses (`409` while the crawl is running)
  - `GET /api/projects/{project_id}/pages/{page_id}` — Full crawled page detail including `page_text` and extracted intelligence
- **Chat (`app/api/chat.py`)**: `GET /api/chat/status`, `POST /api/chat`, `GET /api/conversations`, `GET /api/conversations/{conversation_id}/messages`
- **Planning & Approvals (`app/api/tasks.py`)**: `POST /api/tasks/plan`, `GET /api/tasks`, `GET /api/tasks/{task_id}`, `POST /api/tasks/{task_id}/approve`, `POST /api/tasks/{task_id}/reject`, `POST /api/tasks/{task_id}/cancel`
- **Execution & Audit (`app/api/tasks.py`)**: `POST /api/tasks/{task_id}/execute`, `GET /api/tasks/{task_id}/execution`, `GET /api/tasks/{task_id}/steps`, `GET /api/tasks/{task_id}/logs`, `GET /api/activity`, `GET /api/dashboard/summary`
- **Tools & Scoped File Browser (`app/api/tasks.py`)**: `GET /api/tools`, `GET /api/workspace/list`, `GET /api/workspace/read`
- **Website Analyzer (`app/api/website_analyzer.py`)**:
  - `POST /api/website-analyzer/plan` — Create an explicit human-approval-required `web.fetch_page` task plan for a validated public URL
  - `POST /api/website-analyzer/tasks/{task_id}/execute` — Execute an approved `web.fetch_page` task, run local Ollama analysis, and persist the report
  - `GET /api/website-analyzer/analyses` — List persisted Website Intelligence reports newest first
  - `GET /api/website-analyzer/analyses/{analysis_id}` — Retrieve a saved Website Intelligence report by `analysis_id`
  - `GET /api/website-analyzer/tasks/{task_id}/report` — Retrieve the persisted Website Intelligence report linked to a completed task

---

## 4. Frontend (`frontend/src/`)

- Built with Next.js App Router (`16.4.6`), React 19, TypeScript, Tailwind CSS v4, and `lucide-react`.
- Shared `DashboardShell` (`frontend/src/components/DashboardShell.tsx`) and `SidebarNav` (`frontend/src/components/SidebarNav.tsx`) provide the navigation shell, theme toggle (`frontend/src/components/ThemeProvider.tsx`), and live Backend + Ollama health telemetry.
- Markdown chat responses are rendered through a React-only AST-free `MarkdownContent` component (`frontend/src/components/MarkdownContent.tsx`) without `dangerouslySetInnerHTML`.
