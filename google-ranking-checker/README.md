# Bing Ranking Checker (Local Microsoft Edge Automation)

An independent, local-first web application inside `D:\Local Ai Agents\google-ranking-checker` that launches your locally installed **Microsoft Edge** browser (`msedge.exe`, visible headed mode) against **Microsoft Bing Search** (`https://www.bing.com/search?q=...&mkt=en-IN&cc=IN&setlang=en`) to extract organic results, calculate position, and capture screenshot evidence (with Manual Paste fallback preserved).

## Project Isolation & Automation Rules

- Completely separate from the existing **Local AI Agent** backend, frontend, database, dependencies, and configuration.
- Does **not** connect to `data/agent.db` or create any database files/migrations.
- Automatic search engine is **Microsoft Bing only** — Google Search is never opened anywhere in the automatic workflow.
- Uses installed **Microsoft Edge** in visible headed mode without stealth plugins, proxies, third-party SERP APIs, or CAPTCHA bypass.
- Market/Location transparency: Applies Bing India market parameters (`mkt=en-IN`, `cc=IN`, `setlang=en`) without appending `"Jaipur"` to keywords; Bing URL parameters do not guarantee city-level Jaipur overrides.

## Tech Stack

- **Backend:** FastAPI, Python 3.11, Pydantic v2, Uvicorn (`127.0.0.1:8001`)
- **Frontend:** Next.js 16, React 19, TypeScript, Tailwind CSS v4 (`127.0.0.1:3001`)
- **Tests:** Pytest (`tests/`), Vitest + Testing Library (`frontend/src/components/__tests__/`)

## Setup & Local Startup Commands (Windows)

### Backend Setup & Run (`127.0.0.1:8001`)

```powershell
cd "D:\Local Ai Agents\google-ranking-checker"
D:\Python311\python.exe -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

cd "D:\Local Ai Agents\google-ranking-checker\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

### Frontend Setup & Run (`127.0.0.1:3001`)

```powershell
cd "D:\Local Ai Agents\google-ranking-checker\frontend"
npm install
npm run build
npm run start
```

Or run frontend in development mode:

```powershell
cd "D:\Local Ai Agents\google-ranking-checker\frontend"
npm run dev
```

Open `http://127.0.0.1:3001` in your browser.

## Environment Configuration

Copy `.env.example` to `.env` in `D:\Local Ai Agents\google-ranking-checker` if you want non-default local settings (explicit shell environment variables take precedence over `.env`):

| Variable | Default | Description |
| --- | --- | --- |
| `BACKEND_HOST` | `127.0.0.1` | FastAPI bind host (loopback default) |
| `BACKEND_PORT` | `8001` | Validated TCP port (`1–65535`) |
| `CORS_ORIGINS` | `http://127.0.0.1:3001,http://localhost:3001` | Allowed frontend origins |
| `MAX_REQUEST_BODY_BYTES` | `65536` | Request body byte cap (`>= 1024`) |
| `LOG_LEVEL` | `INFO` | Python logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |
| `NEXT_PUBLIC_API_BASE_URL` | `http://127.0.0.1:8001` | Frontend API base URL |

## Verification & Security Commands

### Backend (`pytest` & `pip-audit`)

```powershell
cd "D:\Local Ai Agents\google-ranking-checker"
.\backend\.venv\Scripts\python.exe -m pytest -v
.\backend\.venv\Scripts\python.exe -m pip_audit -r backend\requirements.txt
```

To install dev security tooling (`pip-audit`) in the isolated backend virtual environment without altering runtime `requirements.txt`:

```powershell
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

### Frontend (`vitest`, `tsc`, `next build`, `npm audit`)

```powershell
cd "D:\Local Ai Agents\google-ranking-checker\frontend"
npm test
npm run typecheck
npm run build
npm audit
npm audit --omit=dev
```
