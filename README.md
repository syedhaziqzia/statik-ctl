<div align="center">
  <img src="assets/logo.png" alt="Statik Logo" width="116" />

  <h1>Statik — Visual Workspace &amp; Process Switchboard</h1>

  <p>
    <strong>A Windows-first visual workspace and local process switchboard with animated dependency wires, live CPU/RAM sparklines, and real-time SSE log streaming.</strong>
  </p>

  <p>
    <em>Built as an open-source, zero-Docker, zero-build local control plane for multi-service dev stacks.</em>
  </p>

  <p>
    <img src="https://img.shields.io/badge/Tests-8%20passing-22c55e?style=flat-square" alt="Tests: 8 passing" />
    <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI 0.115+" />
    <img src="https://img.shields.io/badge/Python-3.10+-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/Frontend-Vanilla%20JS%20%E2%80%A2%20Zero%20Build-0f172a?style=flat-square&logo=javascript&logoColor=f7df1e" alt="Frontend: Vanilla JS" />
    <img src="https://img.shields.io/badge/License-MIT-3b82f6?style=flat-square" alt="License: MIT" />
    <img src="https://img.shields.io/badge/Storage-SQLite%20%E2%80%A2%20Local--First-10b981?style=flat-square" alt="Storage: SQLite Local-First" />
  </p>
</div>

---

## Preview

<!-- Replace with your captured screenshot or animated GIF -->
![Statik Switchboard Preview](assets/statik-preview.gif)

> *Placeholder: drop a screenshot or recording at `assets/statik-preview.gif` showing the dark monochrome canvas, live Bezier wires, and SSE log drawer.*

---

## Features

- **Visual Monochrome Canvas (`#0a0a0a`)** — Drag-and-drop service cards with persisted coordinates, background panning, and one-click fit-to-view.
- **Animated SVG Bezier Wires** — Connects dependent services dynamically and shifts state in real time (emerald pulse when running, amber when starting, red on crash or port conflict).
- **Live Process Control & Telemetry** — Start, stop, restart, or boot/shutdown an entire workspace in dependency order, with real-time PID badges, port links, and SVG CPU/RAM sparklines polled from `psutil`.
- **Clean Windows Process-Tree Termination** — Recursively stops child processes via `psutil` with an automatic `taskkill /T /F` fallback so no orphaned background servers linger.
- **Local Folder Scanner** — Point Statik at any Windows folder (including quoted paths from *"Copy as path"*) to auto-detect Python/FastAPI, Node/Vite, static HTML, `.git` branch/remote, `.env` keys (never secret values), and scripts (`.ps1`, `.bat`, `.cmd`, `.sh`, `.py`).
- **Bottom-Docked SSE Log Drawer** — Streams live `stdout`, `stderr`, and system lifecycle events over Server-Sent Events with per-node filter tabs, resize handle, auto-scroll toggle, and clear button.
- **Instant Demo Workspace** — Automatically seeded on first run with safe local Python API, static frontend, and heartbeat echo workers so Statik works immediately after cloning.

---

## Architecture

```text
+-------------------------------------------------------------------+
|                     Statik Web UI (frontend/)                     |
|   index.html · styles.css · app.js (Vanilla HTML/CSS/JS, 0 build) |
|   Draggable Nodes · SVG Bezier Wires · Sparklines · SSE Log UI    |
+---------------------------------+---------------------------------+
                                  | HTTP REST + EventSource (SSE)
                                  v
+-------------------------------------------------------------------+
|                   Statik API Server (backend/)                    |
|   main.py (FastAPI + Localhost CORS + Static Frontend Mount)      |
|   +-- db.py              stdlib sqlite3 (workspaces/nodes/edges)  |
|   +-- detector.py        local stack, .git, .env & script scanner |
|   +-- process_manager.py subprocess + psutil + SSE ring buffers   |
|   +-- schemas.py         Pydantic v2 models & JSON error envelopes|
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|               Local Windows Processes & statik.db                 |
+-------------------------------------------------------------------+
```

### Repository Layout

```text
statik-ctl/
├── assets/
│   └── logo.png             # Statik logo (and future preview screenshots/GIFs)
├── backend/
│   ├── __init__.py
│   ├── main.py              # FastAPI app, localhost CORS, mounts frontend/
│   ├── db.py                # SQLite schema + seeded Demo Workspace
│   ├── detector.py          # Windows-friendly project & stack scanner
│   ├── process_manager.py   # Subprocess/psutil orchestration & SSE buffers
│   └── schemas.py           # Pydantic v2 request/response schemas
├── frontend/
│   ├── index.html           # Statik switchboard shell & Scan modal
│   ├── styles.css           # Minimalist dark monochrome styling
│   ├── app.js               # Canvas drag/pan, Bezier wires, sparklines, SSE
│   └── logo.png             # App navbar logo & browser favicon
├── tests/
│   └── test_statik_ctl.py   # Pytest suite (DB, detector, processes, SSE)
├── requirements.txt
├── .gitignore
├── LICENSE
└── README.md
```

---

## Windows Quickstart

Prerequisites: **Python 3.10+** on Windows.

```powershell
# 1. Clone the repository
git clone https://github.com/your-username/statik-ctl.git
cd statik-ctl

# 2. (Optional) Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Launch Statik
uvicorn backend.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** in your browser. The built-in **Demo Workspace** is seeded automatically — click **Boot Workspace** to see live Bezier wires, CPU/RAM sparklines, and streaming SSE logs immediately.

### Running Tests

```powershell
python -m pytest -v
```

---

## API Reference

All errors return a consistent JSON envelope: `{"error": "...", "code": "...", "detail": ...}`.

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service health check (`{"service": "Statik", "status": "ok"}`). |
| `GET` | `/api/workspaces` | List all workspaces along with their nodes and edges. |
| `GET` | `/api/workspaces/{id}` | Fetch a single workspace by ID. |
| `POST` | `/api/workspaces` | Create a workspace with optional initial nodes and edges. |
| `DELETE` | `/api/workspaces/{id}` | Stop any running nodes and delete a workspace. |
| `POST` | `/api/workspaces/scan` | Scan a local folder path; set `create_workspace: true` to persist immediately. |
| `PUT` | `/api/workspaces/{id}/layout` | Persist updated node `(x, y)` coordinates and optional edges. |
| `POST` | `/api/workspaces/{id}/boot` | Start all `auto_start` nodes in topological dependency order. |
| `POST` | `/api/workspaces/{id}/shutdown` | Gracefully stop all running nodes in reverse dependency order. |
| `POST` | `/api/workspaces/{id}/nodes` | Add a node to an existing workspace. |
| `DELETE` | `/api/nodes/{id}` | Stop and remove a single node. |
| `POST` | `/api/nodes/{id}/start` | Spawn a node process (checks CWD, binary availability, and port conflicts). |
| `POST` | `/api/nodes/{id}/stop` | Cleanly terminate a node's entire process tree. |
| `GET` | `/api/nodes/{id}/status` | Live PID, state, uptime, port conflict info, `cpu_percent`, and `memory_mb`. |
| `GET` | `/api/nodes/{id}/logs` | Server-Sent Events (`text/event-stream`) live log stream (`?tail=100&follow=true`). |

Interactive OpenAPI docs are available at **http://127.0.0.1:8000/docs**.

---

## License

Licensed under the [MIT License](LICENSE).
