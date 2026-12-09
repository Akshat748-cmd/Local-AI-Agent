# Security Architecture & Known Caveats

The Local-First Personal AI Agent is built around defense-in-depth for a single-user local Windows 11 workstation.

---

## 1. Localhost-Only Attack Surface

- **Backend (`uvicorn`)**: Binds strictly to `127.0.0.1:8000`.
- **Frontend (`next`)**: Binds strictly to `127.0.0.1:3000`.
- **CORS**: Restricted to `http://127.0.0.1:3000` and `http://localhost:3000`.
- **Local AI**: All inference runs against local Ollama (`http://127.0.0.1:11434`). Zero external LLM APIs or cloud telemetry are used.
- **Request Limits**: Middleware caps incoming request payloads (`262144` bytes max) to prevent oversized memory pressure.

---

## 2. Human-in-the-Loop Approval Gate

- No tool can execute automatically during chat or planning.
- `ToolExecutor` rejects any task that is not `APPROVED`, lacks an active `APPROVED` record for the current `plan_version`, fails `plan_hash` verification, or receives modified `step_arguments`.
- If a task was mid-execution (`EXECUTING`) when the backend restarted, `recover_interrupted_tasks()` moves it to `NEEDS_REVIEW` and marks approval `INVALIDATED`, requiring fresh human approval before re-running.

---

## 3. Tool Restrictions & Disabled Dangerous Tools

- **Enabled executable tools (`executable=True`)**:
  - `web.fetch_page`
  - `workspace.list_dir`
  - `workspace.read_file`
  - `notes.save_summary`
- **Disabled tools (`executable=False`)**:
  - `workspace.write_file` (arbitrary workspace writes disabled)
  - `system.run_command` (shell/OS command execution disabled)
- Both disabled tools are rejected by the planner/executor and cannot be toggled on from the Settings UI.

---

## 4. `web.fetch_page` SSRF & DNS Rebinding Controls

- Only `http://` and `https://` URLs with valid public hostnames are accepted; localhost, private LAN ranges, loopback, link-local, multicast, reserved, and cloud metadata IPs (`169.254.169.254`, etc.) are blocked.
- **DNS IP Pinning + TLS SNI Preservation**: DNS resolution checks that every returned IP is public, then connects directly to the validated public IP while preserving the original `Host` header and TLS `sni_hostname` so HTTPS certificate verification validates the real target domain without opening a DNS rebinding window.
- **Redirects**: Handled hop-by-hop (`follow_redirects=False` in transport), re-validating every redirect target before connecting, with capped redirect depth (`max_redirects=5`), strict timeout (`10s`), and byte cap (`524288` bytes).

---

## 5. Workspace Containment & Windows File-System Caveat

- `workspace.list_dir` and `workspace.read_file` normalize and resolve paths inside `workspace_root`, rejecting `..` traversal, absolute paths outside root, symlinks, Windows junctions/reparse points, `.env*`, credential/key/token/secret filenames, `.db`/`.sqlite`, `.venv`, `node_modules`, `.git`, binary files, and oversized files (`131072` bytes cap).
- **Windows Caveat**: Standard Windows Python does not support `os.O_NOFOLLOW`. To reduce symlink/TOCTOU risks on Windows, `WorkspaceTools.read_file` combines pre-open path/reparse-point validation with post-open `os.lstat()` vs. `os.fstat()` verification comparing `(st_dev, st_ino)` on the open file descriptor.
- `notes.save_summary` writes `.md` files exclusively inside `workspace_root/data/notes` (`O_CREAT` without overwrite by default, enforcing size cap `65536` bytes and logging an `ArtifactModel` record).

---

## 6. Prompt Injection & Untrusted Data Boundary

- Fetched webpage HTML/text and read workspace files are treated strictly as **untrusted data**.
- Extracted content is stored cleanly in SQLite (`step_execution_results`), rendered safely in React without `dangerouslySetInnerHTML`, and never evaluated as Python, shell commands, or automatic follow-up tool calls.

---

## 7. Honest Current Scope Boundaries

- Designed for **single-user local execution** (no multi-user auth/RBAC layer).
- Multi-step plans execute against static human-approved arguments (`plan_hash`) rather than dynamically mutating later tool arguments from earlier step results.
- Not designed as an autonomous background daemon or unsupervised multi-agent swarm.
