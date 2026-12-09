# User Guide

The Local-First Personal AI Agent dashboard runs at `http://127.0.0.1:3000` and is organized into 7 workspaces accessible from the left sidebar.

---

## 1. Overview (`/`)

The Overview screen gives you a real-time snapshot of your local assistant:
- **System Readiness Badge**: Shows live readiness across FastAPI, SQLite, Workspace scope, and Ollama (`qwen3:1.7b`).
- **Summary Cards**: Displays Total Tasks, Completed Tasks, Pending Approvals, and active Local AI Model.
- **Ask Your AI Agent**: Submit a task instruction directly from Overview to generate an approval-gated execution plan without executing any tool yet.
- **Recent Activity & System Health**: Links directly to pending approvals, tasks, and system configuration.

---

## 2. Chat (`/chat`)

- **Local Multi-Turn Chat**: Talk directly with the local Ollama model (`qwen3:1.7b`). Responses are formatted with clean Markdown and persisted in SQLite.
- **Conversation Sidebar**: Browse past conversations, resume any thread, or click **+ New** to start a fresh conversation. On smaller screens, a dropdown conversation selector is available.

---

## 3. Tasks (`/tasks`)

- **Create Task Plans**: Enter a task instruction (e.g., analyze a demo report or fetch a public URL) and click **Generate Plan**.
- **Inspect Plan Details**: Every task displays:
  - Objective and ordered steps (`tool_name`, exact static `arguments`, and `risk_level`)
  - Missing information and clarification questions (if applicable)
  - Plan version (`v1`, `v2`, ...) and cryptographic plan hash
  - Approval status (`PENDING`, `APPROVED`, `REJECTED`, `INVALIDATED`)
- **Controlled Execution**:
  - When status is `APPROVED`, click **Execute Approved Task** to run steps sequentially.
  - View step outputs (extracted page metadata, directory entries, file contents, saved note artifact path) and chronological execution logs.
- **Cancel Tasks**: Tasks in active/pending states can be cancelled through an explicit confirmation dialog.

---

## 4. Approvals (`/approvals`)

- **Dedicated Review Queue**: Filter and review tasks waiting for approval (`AWAITING_APPROVAL` or `NEEDS_REVIEW`).
- **Read-Only vs. Write Classification**: Clearly highlights whether a plan only uses read-only tools (`web.fetch_page`, `workspace.list_dir`, `workspace.read_file`) or performs approved note writes (`notes.save_summary`).
- **Decision Actions**:
  - **Approve `vN`**: Grants execution permission bound strictly to the reviewed plan version, hash, and step arguments.
  - **Reject**: Marks the plan rejected (with optional comment) after confirmation.

---

## 5. Activity (`/activity`)

- **Full Audit Timeline**: Displays chronological task, approval, execution, and failure events stored in SQLite (`task_events`), helping you trace every plan creation, approval decision, step run, or startup recovery event.

---

## 6. Files (`/files`)

- **Scoped Read-Only Workspace Browser**: Inspect directories and text files inside the configured workspace root (defaults to the repository root).
- **Safety Guarantees**:
  - Strictly read-only (no rename, edit, or delete controls).
  - Enforces the same security guards as `workspace.read_file`: `.env`, credential/secret/key files, binaries, large files, and path traversal are blocked automatically.
  - Displays an **Untrusted Local Data** notice whenever previewing file contents.

---

## 7. Settings (`/settings`)

- Read-only operational panel showing live diagnostics for:
  - **Local AI (Ollama)**: Connection reachability, active model (`qwen3:1.7b`), status
  - **FastAPI Backend**: Host/port bindings (`127.0.0.1:8000`), version, environment
  - **SQLite Storage**: Database path, `WAL` mode, `PRAGMA foreign_keys` status, backup command reference
  - **Workspace Scope**: Root path and `data/notes` target
  - **Security & Registered Tool Catalog**: Lists enabled tools and confirms restricted tools (`workspace.write_file`, `system.run_command`) remain locked and disabled.

---

## Database Backup & Restore

Run these commands with the Python 3.11 `.venv` (ideally when backend writes are idle):

Create a backup (from the repository root):
```powershell
cd backend
.\.venv\Scripts\python.exe -m app.database.backup
```

Restore from a backup file (from the repository root):
```powershell
cd backend
.\.venv\Scripts\python.exe -m app.database.backup --restore "..\data\backups\<backup-file>.db"
```
