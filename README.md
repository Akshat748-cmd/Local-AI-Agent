# Local-First Personal AI Agent

A private, local-first AI assistant and approval-gated task agent built for Windows 11. It runs **100% locally** using **Ollama (`qwen3:1.7b`)**, **FastAPI (Python 3.11.9)**, **SQLite**, and a **Next.js 16 Dashboard**.

## Key Capabilities

- **Local AI Chat**: Multi-turn local conversations via Ollama with Markdown rendering and persistent SQLite conversation history.
- **Structured Task Planning**: Natural-language instructions converted by `AgentPlanner` into ordered, tool-mapped, risk-classified execution plans (`plan_version` + `plan_hash`).
- **Explicit Human-in-the-Loop Approval**: No tool executes until the user explicitly approves the exact plan version and arguments. Approval invalidates automatically if the plan changes.
- **Controlled Tool Execution**:
  - `web.fetch_page` — Fetch and summarize public HTTP/HTTPS pages with SSRF validation, DNS IP pinning, and TLS SNI verification.
  - `workspace.list_dir` — List directories strictly within the configured workspace root.
  - `workspace.read_file` — Read safe workspace text files while blocking `.env`, secrets, keys, binaries, and path traversal.
  - `notes.save_summary` — Save approved markdown summary notes strictly inside `data/notes/`.
- **Restricted Tools Remain Disabled**: `workspace.write_file` and `system.run_command` are registered as non-executable (`executable=False`) and cannot be enabled from the UI.
- **Durable SQLite Persistence**: Conversations, messages, task plans, approvals, execution runs, step outputs, task events, logs, and artifact metadata persist across restarts in `data/agent.db` (relative to the repository root).

---

## Quick Start (Windows)

Once prerequisites and environments are installed (see [INSTALLATION.md](INSTALLATION.md)):

1. Start the full application (checks Ollama, starts FastAPI `127.0.0.1:8000` and Next.js `127.0.0.1:3000`, opens dashboard):
   ```bat
   start-agent.bat
   ```
   Optional flags:
   - `start-agent.bat -NoBrowser` — start services without opening a browser tab
   - `start-agent.bat -Dev` — start Next.js in development mode even when a production build exists

2. Stop all launched processes cleanly:
   ```bat
   stop-agent.bat
   ```

3. Open the dashboard manually if needed:
   - Dashboard UI: `http://127.0.0.1:3000`
   - Backend Health: `http://127.0.0.1:8000/api/health`
   - System Status: `http://127.0.0.1:8000/api/system/status`

---

## Quick Start (macOS)

1. Start Ollama, then launch the backend and frontend:
   ```bash
   ./start-agent.sh
   ```
   Optional flags:
   - `./start-agent.sh --no-browser` — start services without opening a browser tab
   - `./start-agent.sh --dev` — force Next.js dev mode (`npm run dev`)

2. Stop both services cleanly:
   ```bash
   ./stop-agent.sh
   ```

---

## Manual Startup Commands

### Backend (Python 3.11 Virtual Environment)

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Frontend (Next.js)

```powershell
cd frontend
npm run build
npm run start
```

Or for frontend development with hot reload:

```powershell
cd frontend
npm run dev
```

---

## Testing & Verification

### Backend Tests (Python 3.11 `.venv` required)

From the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest -v
```

### Frontend Tests, Typecheck & Build

```powershell
cd frontend
npm test
npm run typecheck
npm run build
```

---

## Documentation Index

- [INSTALLATION.md](INSTALLATION.md) — Windows setup, Python 3.11 `.venv`, Ollama `qwen3:1.7b`, Node/Next.js setup
- [USER_GUIDE.md](USER_GUIDE.md) — Walkthrough of all 7 dashboard pages, approvals, files, and SQLite backups
- [ARCHITECTURE.md](ARCHITECTURE.md) — System design, API endpoints, database schema, and execution pipeline
- [SECURITY.md](SECURITY.md) — Security posture, SSRF/DNS pinning, path containment, Windows file-check notes, and limitations
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md) — Common startup, Ollama, port, Python version, and SQLite fixes
