<div align="center">

<img src="assets/logo.png" alt="Statik Logo" width="112" />

# Statik — Visual Workspace &amp; Process Switchboard

A local-first visual workspace and process switchboard for mapping, booting, and monitoring multi-service dev stacks on Windows — no Docker, no build step.

<p>
  <img src="https://img.shields.io/badge/Tests-15%20passing-22c55e?style=flat" alt="Tests: 15 passing" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat&logo=fastapi&logoColor=white" alt="FastAPI 0.115+" />
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/SQLite-Local--First-0ea5e9?style=flat&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Frontend-Vanilla%20JS-ca8a04?style=flat&logo=javascript&logoColor=white" alt="Vanilla JS" />
  <img src="https://img.shields.io/badge/License-MIT-6366f1?style=flat" alt="License: MIT" />
</p>

</div>

---

<p align="center"><img src="assets/statik-preview.png" alt="Statik Visual Switchboard" width="900" /></p>

<details>
<summary>More screenshots (Node Inspector &amp; Folder Scan)</summary>
<br />
<p align="center">
  <img src="assets/statik-inspector.png" alt="Statik Node Inspector" width="900" />
</p>
<p align="center">
  <img src="assets/statik-scanned.png" alt="Statik Folder Scan" width="900" />
</p>
</details>

## How to Run Locally (Windows)

**You need:** [Python 3.10+](https://www.python.org/downloads/) and [Git](https://git-scm.com/).

### 1. Clone the repository

```powershell
git clone https://github.com/syedhaziqzia/statik-ctl.git
cd statik-ctl
```

### 2. Create a virtual environment *(optional, recommended)*

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> If PowerShell blocks activation, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

### 4. Launch Statik

```powershell
python statik.py
```

Statik checks that port `8000` is free, starts the local server, and opens **http://127.0.0.1:8000** in your browser automatically. You can also pass `--port 8001` or `--no-browser`.

For development with auto-reload:

```powershell
uvicorn backend.main:app --reload --port 8000
```

---

## Quick Walkthrough

1. **Boot the Demo Workspace** — On first launch, Statik seeds a 3-service demo stack. Click **Boot** (or press `B`) to start everything in dependency order and watch the live wires, health badges, and CPU/RAM sparklines.
2. **Scan a Local Folder** — Click **Scan** (`S`) and paste any Windows project path to auto-detect Python/FastAPI, Node/Vite, static sites, scripts, and `.env` variable names.
3. **Inspect & Wire Services** — Click any service card (or press `N` to add one) to open the right-side **Node Inspector** drawer to edit commands, health checks, auto-restart, and connections. You can also press `C` to wire dependencies directly on the canvas.
4. **Edit Ports Inline** — Click a card's `:port` badge (or `+ port`) to change its port right on the card, and click `↗` when running to open the service in your browser.
5. **Stream Live Logs & Use Shortcuts** — Press `L` (or click the bottom bar) to expand the SSE log drawer with search, error filtering, and one-click copy. Press `?` anytime to view all shortcuts (`N` new node, `S` scan, `C` connect, `F` fit view, `L` logs, `B` boot, `Esc` close).

---

## Features

- **Single-Command Launcher** — Run `python statik.py` for port collision checks, clean startup, and automatic browser launch.
- **Visual Monochrome Canvas** — Drag-and-drop service cards with command previews, animated Bezier dependency wires, saved layouts, and zoom/fit controls.
- **Right-Side Node Inspector** — Non-blocking drawer for creating, editing, deleting, and wiring nodes without leaving the canvas.
- **Inline Port Box & Workspace Controls** — Change ports directly on cards, rename workspaces inline, or spin up new workspaces from the topbar.
- **HTTP Health Checks & Auto-Restart** — Optional localhost health polling (`HEALTHY` / `STARTING` / `UNHEALTHY`) and automatic crash recovery with restart counters.
- **Live Telemetry & Clean Windows Stop** — Real-time PID, uptime, and CPU/RAM sparklines via `psutil`, plus full process-tree teardown (`psutil` + `taskkill /T /F`) so no orphan processes stay behind.
- **Local Folder Scanner** — Detects Python, Node/Vite, static HTML, Git metadata, scripts, and `.env` keys in one click.
- **Collapsible SSE Log Drawer** — Starts collapsed to keep the canvas roomy; expands to stream live `stdout`/`stderr` per node with search, error filter, resize handle, and copy.

---

## Architecture

```mermaid
flowchart TD
    UI["Statik UI (frontend/)<br/>Vanilla HTML · CSS · JS · SVG · SSE"]
    API["FastAPI Server (backend/main.py)<br/>REST API · Static Mount · JSON Errors"]
    DB["SQLite Store (backend/db.py)<br/>workspaces · nodes · edges"]
    DET["Folder Scanner (backend/detector.py)<br/>Python · Node · Vite · Static · Scripts"]
    PM["Process Manager (backend/process_manager.py)<br/>psutil · Health Checks · Auto-Restart · SSE"]

    UI -- "REST + SSE" --> API
    API --> DB
    API --> DET
    API --> PM
```

---

## API Overview

Interactive Swagger docs are available at **http://127.0.0.1:8000/docs** while Statik is running.

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Check server readiness |
| `GET` | `/api/workspaces` | List workspaces with nodes and edges |
| `POST` | `/api/workspaces` | Create a workspace |
| `PUT` | `/api/workspaces/{id}` | Rename or update a workspace |
| `DELETE` | `/api/workspaces/{id}` | Stop services and delete a workspace |
| `POST` | `/api/workspaces/scan` | Scan a local folder (optionally import) |
| `PUT` | `/api/workspaces/{id}/layout` | Save node coordinates and edges |
| `POST` | `/api/workspaces/{id}/boot` | Boot `auto_start` nodes in dependency order |
| `POST` | `/api/workspaces/{id}/shutdown` | Stop all running nodes in a workspace |
| `POST` | `/api/workspaces/{id}/nodes` | Add a node |
| `PUT` | `/api/nodes/{id}` | Update a node's settings |
| `DELETE` | `/api/nodes/{id}` | Stop and delete a node |
| `POST` | `/api/workspaces/{id}/edges` | Create a dependency wire |
| `DELETE` | `/api/edges/{id}` | Delete a dependency wire |
| `POST` | `/api/nodes/{id}/start` | Start a node (validates CWD, binary, port) |
| `POST` | `/api/nodes/{id}/stop` | Stop a node's full process tree |
| `GET` | `/api/nodes/{id}/status` | Live state, PID, health, restarts, CPU %, RAM MB |
| `GET` | `/api/nodes/{id}/logs` | SSE live log stream (`?tail=100&follow=true`) |

---

## Local-First & Security

- **Localhost-only by default** — Statik binds to `127.0.0.1`, restricts CORS to loopback origins, and limits HTTP health checks strictly to `localhost` / `127.0.0.1` / `[::1]` with no external redirects.
- **Secrets stay untouched** — The folder scanner reads `.env` variable names only; secret values are never read, logged, or stored.
- **Zero cloud or telemetry** — All workspace state lives in a local SQLite file (`statik.db`, or a custom path via `STATIK_DB_PATH`) with no external CDNs, analytics, or network calls.

---

## Tests & License

Run the test suite:

```powershell
python -m pytest -v
```

Licensed under the [MIT License](LICENSE).
