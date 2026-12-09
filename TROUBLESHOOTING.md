# Troubleshooting Guide

---

## 1. Wrong Python Version (`python` runs Python 3.14 instead of 3.11)

**Symptom:** Running `pytest` or `python -m uvicorn` fails with missing packages or environment mismatches.

**Fix:** Always invoke the project's Python 3.11 virtual environment interpreter explicitly:

```powershell
py -3.11 --version
.\backend\.venv\Scripts\python.exe -m pytest -v
```

---

## 2. Ollama Offline or `qwen3:1.7b` Missing

**Symptom:** Dashboard shows `Ollama Offline` or `Model Missing`.

**Fix:**
1. Check if Ollama is running on `http://127.0.0.1:11434`:
   ```powershell
   Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags"
   ```
2. If not running, start the Ollama desktop app or run `ollama serve`.
3. If `qwen3:1.7b` is not listed in `models`, pull it:
   ```powershell
   ollama pull qwen3:1.7b
   ```

---

## 3. Port `8000` or `3000` Already in Use

**Symptom:** `start-agent.bat` warns that `127.0.0.1:8000` or `127.0.0.1:3000` is already listening.

**Fix:**
1. Stop previously launched processes with:
   ```bat
   stop-agent.bat
   ```
2. Check which PID holds the port if an external process is still open:
   ```powershell
   Get-NetTCPConnection -LocalPort 8000,3000 -State Listen | Select-Object LocalAddress,LocalPort,OwningProcess
   ```

---

## 4. Plan Execution Rejected (`403` / `NEEDS_REVIEW` / `INVALIDATED`)

**Symptom:** Executing a task returns `403` or shows `INVALIDATED` / `NEEDS_REVIEW`.

**Cause:**
- The task was not yet approved (`WAITING_APPROVAL`), or
- The plan changed after approval, or
- The backend restarted mid-execution and recovery moved the interrupted `EXECUTING` task to `NEEDS_REVIEW`.

**Fix:** Review the task steps on `/approvals` and approve the current plan version (`Approve vN`) before clicking **Execute Approved Task**.

---

## 5. `Files` Browser Shows `403` / Blocked File Error

**Symptom:** Opening `.env`, `.db`, keys, or files outside the configured workspace root fails with a security alert.

**Cause:** This is expected behavior from `WorkspaceTools` path containment and sensitive-file protection.

---

## 6. SQLite Database Lock or Recovery

### Manual Restore from Backup (Recommended)
1. Stop the backend and frontend completely (`stop-agent.bat` on Windows, or `Ctrl+C` in the terminal windows on macOS/Linux).
2. Choose a backup file from `data/backups/agent-YYYYMMDD-HHMMSS.db`.
3. Copy it over the active database file (`data/agent.db`), removing any stale `-wal` / `-shm` sidecar files:
   ```bash
   # macOS / Linux (from repo root)
   rm -f data/agent.db-wal data/agent.db-shm
   cp data/backups/agent-YYYYMMDD-HHMMSS.db data/agent.db
   ```
   ```powershell
   # Windows PowerShell (from repo root)
   Remove-Item -Force -ErrorAction SilentlyContinue data\agent.db-wal, data\agent.db-shm
   Copy-Item -Force data\backups\agent-YYYYMMDD-HHMMSS.db data\agent.db
   ```
4. Start the backend and frontend again.

### CLI Backup & Restore
1. Stop the backend cleanly first.
2. Create a safe hot backup before inspecting or restoring (from `backend/`):
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m app.database.backup
   ```
3. Or restore via the CLI utility (from `backend/`):
   ```powershell
   .\.venv\Scripts\python.exe -m app.database.backup --restore "..\data\backups\<backup>.db"
   ```
