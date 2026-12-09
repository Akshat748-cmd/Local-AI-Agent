# Installation Guide (Windows 11)

Follow these steps to install dependencies cleanly for the Local-First Personal AI Agent on Windows 11.

## Prerequisites

1. **Python 3.11.9**
   - Expected path on this workstation: `D:\Python311\python.exe`
   - Verify:
     ```powershell
     D:\Python311\python.exe --version
     ```
   - Note: Global `python` on `PATH` may point to another version (e.g. Python 3.14). Always use `D:\Python311\python.exe` when creating the backend `.venv`, and always invoke backend commands through `backend\.venv\Scripts\python.exe`. Do not uninstall other system Python installations.

2. **Node.js & npm**
   - Verify Node.js (`>= 20`) and npm are available:
     ```powershell
     node --version
     npm --version
     ```

3. **Ollama + `qwen3:1.7b`**
   - Install Ollama for Windows (`ollama` CLI / desktop app).
   - Ensure the Ollama API listens locally on `http://127.0.0.1:11434`.
   - Pull the default model:
     ```powershell
     ollama pull qwen3:1.7b
     ```
   - Verify Ollama models:
     ```powershell
     Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags"
     ```

---

## 1. Backend Environment Setup

```powershell
cd "D:\Local Ai Agents"
D:\Python311\python.exe -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install --upgrade pip
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Verify the backend test suite:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest -v
```

---

## 2. Frontend Setup

```powershell
cd "D:\Local Ai Agents\frontend"
npm install
npm test
npm run typecheck
npm run build
```

---

## 3. Environment Configuration

- Default backend configuration lives in `backend/app/config/settings.py`.
- All defaults target local-only operation:
  - `BACKEND_HOST=127.0.0.1`
  - `BACKEND_PORT=8000`
  - `OLLAMA_BASE_URL=http://127.0.0.1:11434`
  - `OLLAMA_MODEL=qwen3:1.7b`
  - `DATABASE_PATH=D:\Local Ai Agents\data\agent.db`
  - `WORKSPACE_ROOT=D:\Local Ai Agents`
- Frontend API target defaults to `http://127.0.0.1:8000` (configurable via `frontend/.env.local` using `NEXT_PUBLIC_API_BASE_URL`).

---

## 4. First Launch

From `D:\Local Ai Agents`:

```bat
start-agent.bat
```

Open `http://127.0.0.1:3000` in your browser if it does not open automatically.
