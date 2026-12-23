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

## Key Features

- **Visual Monochrome Canvas** — Drag-and-drop service cards (`#0a0a0a` canvas) with persisted SQLite layouts and fit-to-view.
- **Animated Bezier Wires** — Live dependency curves that pulse green when running, amber when starting, and red on crash or port conflict.
- **Process & Telemetry Control** — Start, stop, restart, or boot/shutdown workspaces in dependency order with PID badges, port links, and live CPU/RAM sparklines.
- **Windows Process-Tree Cleanup** — Recursively stops child processes via `psutil` with `taskkill /T /F` fallback.
- **Local Folder Scanner** — Detects Python/FastAPI, Node/Vite, static HTML, `.git`, `.env` keys (never secret values), and scripts.
- **SSE Log Drawer** — Real-time `stdout`/`stderr` streaming with per-node filter tabs, auto-scroll, and clear.
- **Built-In Demo Workspace** — Seeded on first run so Statik works immediately after cloning.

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

## Windows Quickstart

Requires **Python 3.10+** on Windows.

```powershell
git clone https://github.com/syedhaziqzia/statik-ctl.git
cd statik-ctl
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** and click **Boot Workspace** on the seeded **Demo Workspace**.

Run tests:

```powershell
python -m pytest -v
```

---

## API Overview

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

Full interactive OpenAPI docs are available at **http://127.0.0.1:8000/docs**.

---

## License

MIT License — see [LICENSE](LICENSE).
