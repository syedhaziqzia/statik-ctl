<div align="center">

<img src="assets/logo.png" alt="Statik Logo" width="112" />

# Statik — Visual Workspace &amp; Process Switchboard

**A Windows-first visual workspace and local process switchboard for mapping, booting, and monitoring multi-service dev stacks.**

*Open-source, local-first, zero Docker, zero build step.*

<p>
  <img src="https://img.shields.io/badge/Tests-8%20passing-22c55e?style=flat&logo=pytest&logoColor=white" alt="Tests: 8 passing" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat&logo=fastapi&logoColor=white" alt="FastAPI 0.115+" />
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/SQLite-Local--First-0ea5e9?style=flat&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Frontend-Vanilla%20JS-ca8a04?style=flat&logo=javascript&logoColor=white" alt="Vanilla JS" />
  <img src="https://img.shields.io/badge/License-MIT-6366f1?style=flat" alt="License: MIT" />
</p>

</div>

---

<!--
## Preview
Drop a screenshot or GIF at assets/statik-preview.gif and uncomment below:
<p align="center"><img src="assets/statik-preview.gif" alt="Statik Preview" width="880" /></p>
-->

## Getting Started (Windows)

**Prerequisites:** [Python 3.10+](https://www.python.org/downloads/) and [Git](https://git-scm.com/).

### 1. Clone the repository

```powershell
git clone https://github.com/syedhaziqzia/statik-ctl.git
cd statik-ctl
```

### 2. Create a virtual environment *(recommended)*

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> If PowerShell blocks script activation, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

### 4. Start Statik

```powershell
uvicorn backend.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** in your browser *(or change `--port 8000` if port 8000 is already in use)*.

---

## First 60 Seconds

1. **Try the built-in Demo Workspace** — Seeded automatically on first run. Click **Boot Workspace** to start the mock API, static frontend, and echo worker, then watch the animated Bezier wires, live CPU/RAM sparklines, and SSE log drawer.
2. **Import your own project** — Click **Scan Folder**, paste any local Windows path (quoted paths from *"Copy as path"* work too), click **Scan**, and hit **Import Workspace**.
3. **Arrange your switchboard** — Drag service cards anywhere on the canvas (positions save automatically to SQLite) or drag the empty background to pan.
4. **Control & inspect services** — Use **Start / Stop / Restart** per card, click any running `:port` badge to open it, or filter live logs per service in the bottom drawer.

---

## Key Features

- **Visual Monochrome Canvas** — Drag-and-drop service cards (`#0a0a0a` canvas) with persisted layouts and one-click fit-to-view.
- **Animated Bezier Wires** — Dependency curves that pulse green when running, amber while starting, and red on crash or port conflict.
- **Live Telemetry & Port Checks** — Real-time PID badges, CPU/RAM SVG sparklines via `psutil`, and pre-launch port collision detection.
- **Clean Windows Process-Tree Stop** — Recursively terminates child processes with `psutil` and falls back to `taskkill /T /F` so no zombie servers remain.
- **Local Folder Scanner** — Auto-detects Python/FastAPI, Node/Vite, static HTML, `.git` branch/remote, `.env` variable names (never secret values), and scripts (`.ps1`, `.bat`, `.cmd`, `.sh`, `.py`).
- **Real-Time SSE Log Drawer** — Streams `stdout` and `stderr` per node with filter tabs, auto-scroll, resize handle, and clear button.

---

## Architecture

```mermaid
flowchart TD
    UI["Statik UI (frontend/)<br/>Vanilla HTML · CSS · JS · SVG · SSE"]
    API["FastAPI Server (backend/main.py)<br/>REST API · Static Mount · JSON Errors"]
    DB["SQLite Store (db.py)<br/>workspaces · nodes · edges"]
    DET["Folder Scanner (detector.py)<br/>Python · Node · Vite · Static · Scripts"]
    PM["Process Manager (process_manager.py)<br/>psutil · Port Checks · SSE Buffers"]

    UI -- "REST + SSE" --> API
    API --> DB
    API --> DET
    API --> PM
```

---

## API Reference

Interactive Swagger docs are available at **http://127.0.0.1:8000/docs**.

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/workspaces` | List workspaces with nodes and edges |
| `POST` | `/api/workspaces` | Create a workspace |
| `POST` | `/api/workspaces/scan` | Scan a local folder (`create_workspace: true` to import) |
| `PUT` | `/api/workspaces/{id}/layout` | Save node coordinates and optional edges |
| `POST` | `/api/workspaces/{id}/boot` | Boot `auto_start` nodes in dependency order |
| `POST` | `/api/workspaces/{id}/shutdown` | Stop all running nodes in workspace |
| `POST` | `/api/nodes/{id}/start` | Start a node (validates CWD, binary, port) |
| `POST` | `/api/nodes/{id}/stop` | Stop a node's full process tree |
| `GET` | `/api/nodes/{id}/status` | Live state, PID, port conflict, CPU %, RAM MB |
| `GET` | `/api/nodes/{id}/logs` | SSE live log stream (`?tail=100&follow=true`) |

---

## Configuration & Tests

- **Custom database path** *(optional)*: set `STATIK_DB_PATH` before running Uvicorn (defaults to `statik.db` in the repo root).
- **Run test suite**:

```powershell
python -m pytest -v
```

---

## License

MIT License — see [LICENSE](LICENSE).
