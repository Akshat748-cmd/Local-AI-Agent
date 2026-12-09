# System Architecture

The Local-First Personal AI Agent is designed as a single-user, localhost-only desktop web application with strict separation between LLM planning and deterministic tool execution.

---

## 1. High-Level Components

```text
Next.js 16 Dashboard (127.0.0.1:3000)
   ├── Overview, Chat, Tasks, Approvals, Activity, Files, Settings
   ▼ HTTP JSON over localhost
FastAPI Backend (127.0.0.1:8000)
   ├── Chat Service ────────────────► Ollama API (127.0.0.1:11434, qwen3:1.7b)
   ├── AgentPlanner ────────────────► Structured JSON Plan + Risk Classification
   ├── PersistentTaskManager ───────► SQLite (data/agent.db, WAL + FK enabled)
   └── ToolExecutor (Approval Gate)
          ├── web.fetch_page        (WebPageFetcher + SSRF/DNS Pinning)
          ├── workspace.list_dir    (WorkspaceTools)
          ├── workspace.read_file   (WorkspaceTools)
          └── notes.save_summary    (NotesTools -> data/notes/)
```

---

## 2. Backend Layers (`backend/app/`)

- **Configuration (`app/config/settings.py`)**: Pydantic settings binding backend to `127.0.0.1:8000`, Ollama to `127.0.0.1:11434` (`qwen3:1.7b`), workspace scope to `D:\Local Ai Agents`, notes to `data/notes`, and SQLite database to `D:\Local Ai Agents\data\agent.db`.
- **LLM Client (`app/llm/ollama_client.py`)**: Async HTTP client using `httpx` with bounded context windows (`chat_context_max_messages=10`, `chat_context_max_chars=12000`) and live health checks (`/api/tags`).
- **Planner (`app/planner/agent_planner.py`)**: Prompts Ollama to generate schema-validated execution plans against `REGISTERED_TOOLS`. Any unsupported or disabled tool causes planning rejection or requires review rather than silent execution.
- **Persistent Task Manager (`app/tasks/manager.py`)**: Computes canonical `plan_hash`, manages state transitions (`DRAFT`, `PLANNING`, `PLANNED`, `NEEDS_CLARIFICATION`, `AWAITING_APPROVAL`, `NEEDS_REVIEW`, `APPROVED`, `REJECTED`, `EXECUTING`, `COMPLETED`, `FAILED`, `CANCELLED`), and recovers interrupted `EXECUTING` tasks into `NEEDS_REVIEW` + `INVALIDATED` approval on startup.
- **Tool Execution Engine (`app/execution/executor.py`)**:
  - Verifies `status == APPROVED`, `approval_status == APPROVED`, matching `plan_version`, matching `plan_hash`, and exact `step_arguments`.
  - Executes approved steps sequentially and prevents duplicate step execution within an execution run.
  - Notes on execution semantics: approved steps bind to **static pre-approved arguments** (`plan_hash`); earlier step outputs are stored in `step_execution_results` and rendered in the UI, rather than dynamically interpolated into subsequent step arguments at runtime.
- **SQLite Persistence (`app/database/`)**:
  - SQLAlchemy 2 models covering `conversations`, `messages`, `tasks`, `plan_versions`, `plan_steps`, `approvals`, `execution_runs`, `step_execution_results`, `task_events`, `execution_logs`, and `artifacts`.
  - Configures SQLite `WAL` mode, `foreign_keys=ON`, and busy timeout on every connection, plus safe online backup/restore via `sqlite3.Connection.backup()`.

---

## 3. Core API Surface (`/api`)

- **Health & System**: `GET /api/health`, `GET /api/system/status`
- **Chat**: `POST /api/chat`, `GET /api/chat/status`, `GET /api/conversations`, `GET /api/conversations/{id}/messages`
- **Planning & Approvals**: `POST /api/tasks/plan`, `GET /api/tasks`, `GET /api/tasks/{id}`, `POST /api/tasks/{id}/approve`, `POST /api/tasks/{id}/reject`, `POST /api/tasks/{id}/cancel`
- **Execution & Audit**: `POST /api/tasks/{id}/execute`, `GET /api/tasks/{id}/execution`, `GET /api/tasks/{id}/steps`, `GET /api/tasks/{id}/logs`, `GET /api/activity`
- **Tools & Scoped File Browser**: `GET /api/tools`, `GET /api/workspace/list`, `GET /api/workspace/read`

---

## 4. Frontend (`frontend/src/`)

- Built with Next.js App Router (`16.4.6`), React 19, TypeScript, Tailwind CSS v4, and `lucide-react`.
- Shared `DashboardShell` provides a 250px fixed sidebar on desktop, bottom Settings link, and live Backend + Ollama health telemetry.
- Markdown chat responses are rendered through a React-only AST-free `MarkdownContent` component without `dangerouslySetInnerHTML`.
