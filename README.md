<div align="center">

<img src="assets/logo.png" alt="Statik Logo" width="112" />

# Statik

### Visual Workspace &amp; Process Switchboard for Windows

A local-first visual workspace and process switchboard for mapping, booting, and monitoring multi-service dev stacks on Windows — **no Docker, no build step, no cloud.**

<p>
  <img src="https://img.shields.io/badge/Tests-15%20passing-22c55e?style=flat" alt="Tests: 15 passing" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat&logo=fastapi&logoColor=white" alt="FastAPI 0.115+" />
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/SQLite-Local--First-0ea5e9?style=flat&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Frontend-Vanilla%20JS-ca8a04?style=flat&logo=javascript&logoColor=white" alt="Vanilla JS" />
  <img src="https://img.shields.io/badge/License-MIT-6366f1?style=flat" alt="License: MIT" />
</p>

<p>
  <a href="#getting-started">Getting Started</a> &middot;
  <a href="#quick-walkthrough">Quick Walkthrough</a> &middot;
  <a href="#key-features">Features</a> &middot;
  <a href="#keyboard-shortcuts">Shortcuts</a> &middot;
  <a href="#architecture">Architecture</a> &middot;
  <a href="#api-reference">API</a>
</p>

</div>

---

<p align="center">
  <img src="assets/statik-preview.png" alt="Statik Visual Switchboard" width="900" />
</p>

<details>
<summary><strong>More screenshots</strong> — Node Inspector &amp; Folder Scan</summary>
<br />
<p align="center">
  <img src="assets/statik-inspector.png" alt="Statik Node Inspector" width="900" />
</p>
<p align="center">
  <img src="assets/statik-scanned.png" alt="Statik Folder Scan" width="900" />
</p>
</details>

---

## Getting Started

### Prerequisites

- [Python 3.10+](https://www.python.org/downloads/)
- [Git](https://git-scm.com/)
- Windows 10 / 11 (PowerShell)

### Installation &amp; Launch

1. **Clone the repository**

   ```powershell
   git clone https://github.com/syedhaziqzia/statik-ctl.git
   cd statik-ctl
   ```

2. **Create a virtual environment** *(optional, recommended)*

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   > **Note:** If PowerShell blocks script activation, allow local scripts once with:
   > `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

3. **Install dependencies**

   ```powershell
   pip install -r requirements.txt
   ```

4. **Start Statik**

   ```powershell
   python statik.py
   ```

   Statik verifies port `8000` is available, starts the local FastAPI server, and automatically opens **http://127.0.0.1:8000** in your browser.

### Useful Launch Options

| Command | Description |
| :--- | :--- |
| `python statik.py --port 8001` | Run on a custom port |
| `python statik.py --no-browser` | Start the server without opening a browser tab |
| `uvicorn backend.main:app --reload --port 8000` | Run in development mode with auto-reload |

---

## Quick Walkthrough

1. **Boot the Demo Workspace** — First launch seeds a 3-service demo stack. Click **Boot** (or press `B`) to start services in dependency order and watch live wires, health badges, and CPU/RAM sparklines.
2. **Scan a Local Project** — Click **Scan** (`S`) and paste any Windows folder path to auto-detect Python/FastAPI, Node/Vite, static sites, scripts, and `.env` variable names.
3. **Inspect &amp; Wire Services** — Click any service card (or press `N` to add one) to open the right-side **Node Inspector** drawer to configure commands, health checks, auto-restart, and dependencies. Press `C` to wire connections directly on the canvas.
4. **Edit Ports Inline** — Click a card's `:port` badge (or `+ port`) to update its port on the spot, and click `↗` while running to open the service in your browser.
5. **Stream Live Logs** — Press `L` (or click the bottom bar) to expand the SSE log drawer with live search, error filtering, resize handle, and one-click copy.

---

## Key Features

- **Single-Command Launcher** — `python statik.py` handles port collision checks, clean startup, and automatic browser launch.
- **Visual Monochrome Canvas** — Drag-and-drop service cards with command previews, animated Bezier dependency wires, persisted layouts, and zoom/fit controls.
- **Right-Side Node Inspector** — Non-blocking drawer to create, edit, delete, and wire nodes without leaving the canvas.
- **Inline Port &amp; Workspace Controls** — Edit ports directly on cards, rename workspaces inline, and switch or create workspaces from the topbar.
- **HTTP Health Checks &amp; Auto-Restart** — Optional localhost health polling (`HEALTHY` / `STARTING` / `UNHEALTHY`) and automatic crash recovery with restart counters.
- **Live Telemetry &amp; Clean Windows Teardown** — Real-time PID, uptime, and CPU/RAM sparklines via `psutil`, plus full process-tree cleanup (`psutil` + `taskkill /T /F`) so no orphan processes linger.
- **Local Folder Scanner** — One-click detection for Python, Node/Vite, static HTML, Git metadata, runnable scripts, and `.env` keys.
- **Collapsible SSE Log Drawer** — Stays tucked away until needed, then streams live `stdout`/`stderr` per node with search, error filtering, and copy.

---

## Keyboard Shortcuts

Press `?` anywhere in Statik to open the in-app shortcut overlay.

| Key | Action |
| :--- | :--- |
| `B` | Boot all `auto_start` services in dependency order |
| `N` | Create a new service node |
| `S` | Scan a local folder |
| `C` | Connect / wire nodes on the canvas |
| `F` | Fit canvas to view |
| `L` | Toggle the live log drawer |
| `?` | Show keyboard shortcuts |
| `Esc` | Close active drawer or modal |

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

## API Reference

Interactive Swagger documentation is available at **http://127.0.0.1:8000/docs** while Statik is running.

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

## Local-First &amp; Security

- **Localhost-only by default** — Binds to `127.0.0.1`, restricts CORS to loopback origins, and limits HTTP health checks strictly to `localhost` / `127.0.0.1` / `[::1]` with no external redirects.
- **Secrets stay untouched** — The folder scanner reads `.env` variable names only; secret values are never read, logged, or stored.
- **Zero cloud or telemetry** — All state lives in a local SQLite database (`statik.db`, or a custom path via `STATIK_DB_PATH`) with no external CDNs, analytics, or outbound network calls.

---

## Testing &amp; License

Run the test suite:

```powershell
python -m pytest -v
```

Released under the [MIT License](LICENSE).
