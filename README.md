<p align="center">
  <img src="assets/logo.png" alt="Statik Logo" width="108" />
</p>

<h1 align="center">Statik — Visual Workspace &amp; Process Switchboard</h1>

<p align="center">
  <strong>A local-first visual workspace and process switchboard for mapping, booting, and monitoring multi-service dev stacks on Windows — with live telemetry, dependency wiring, and zero cloud dependencies.</strong>
</p>

<p align="center">
  <em>Built as a lightweight, Docker-free, zero-build alternative for orchestrating local dev services.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Tests-15%20passing-brightgreen" alt="Tests: 15 passing" />
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python" /></a>
  <img src="https://img.shields.io/badge/SQLite-Local--First-0ea5e9?logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Frontend-Vanilla%20JS-ca8a04?logo=javascript&logoColor=white" alt="Vanilla JS" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="License: MIT" /></a>
</p>

---

## 🌟 What Statik Does

- **🚀 Single-Command Launcher:** Run `python statik.py` for automatic port-collision checks, clean FastAPI startup, and instant browser launch — no Docker, no npm build step, no config boilerplate.
- **🗺️ Visual Monochrome Canvas:** Drag-and-drop service cards with command previews, animated Bezier dependency wires, persisted layouts, and zoom/fit controls.
- **🎛️ Right-Side Node Inspector:** A non-blocking drawer to create, edit, delete, and wire service nodes without ever leaving the canvas.
- **🔌 Inline Port &amp; Workspace Controls:** Click any card's `:port` badge to edit ports inline, launch running services in your browser with `↗`, rename workspaces inline, or spin up new workspaces from the topbar.
- **💓 HTTP Health Checks &amp; Auto-Restart:** Optional localhost health polling (`HEALTHY` / `STARTING` / `UNHEALTHY`) with automatic crash recovery and restart counters.
- **📊 Live Telemetry &amp; Clean Windows Teardown:** Real-time PID, uptime, and CPU/RAM sparklines via `psutil`, paired with full process-tree cleanup (`psutil` + `taskkill /T /F`) so no orphan processes linger.
- **🔍 Local Folder Scanner:** Point Statik at any Windows project folder to auto-detect Python/FastAPI, Node/Vite, static HTML, Git metadata, runnable scripts, and `.env` variable names in one click.
- **📜 Collapsible SSE Log Drawer:** Stays tucked away to keep the canvas roomy, then expands to stream live `stdout`/`stderr` per node with search, error filtering, resize handle, and one-click copy.

---

## 📸 Application Walkthrough &amp; Workflow

### 1. Visual Switchboard &amp; Live Dependency Canvas
On first launch, Statik seeds a 3-service demo stack. Click **Boot** (or press `B`) to start services in topological dependency order and monitor live wires, health badges, and CPU/RAM sparklines in real time.

<p align="center">
  <img src="assets/statik-preview.png" alt="Statik Visual Switchboard" width="900" />
</p>

<details>
<summary><strong>📸 More Screenshots — Node Inspector &amp; Local Folder Scanner</strong></summary>
<br />

#### 2. Right-Side Node Inspector
Click any service card (or press `N` to add one) to configure commands, working directories, ports, HTTP health checks, auto-restart behavior, and dependency wires.

<p align="center">
  <img src="assets/statik-inspector.png" alt="Statik Node Inspector" width="900" />
</p>

#### 3. Local Folder Scanner
Press `S` (or click **Scan**) and paste any Windows project path to auto-detect stacks, runnable scripts, Git info, and `.env` keys, then import them straight onto the canvas.

<p align="center">
  <img src="assets/statik-scanned.png" alt="Statik Folder Scan" width="900" />
</p>
</details>

---

## ⌨️ Keyboard Shortcuts

Press `?` anywhere in Statik to open the in-app shortcut overlay.

| Key | Action |
| :--- | :--- |
| `B` | Boot all `auto_start` services in dependency order |
| `N` | Create a new service node |
| `S` | Scan a local project folder |
| `C` | Connect / wire nodes on the canvas |
| `F` | Fit canvas to view |
| `L` | Toggle the live SSE log drawer |
| `?` | Show keyboard shortcuts |
| `Esc` | Close active drawer or modal |

---

## 🏗️ Project Structure

```text
statik-ctl/
├── backend/
│   ├── main.py              # FastAPI REST API, static mount & JSON error handling
│   ├── db.py                # Local SQLite persistence (workspaces, nodes, edges)
│   ├── detector.py          # Local folder scanner (Python, Node/Vite, static, scripts, .env keys)
│   ├── process_manager.py   # Process orchestration, psutil telemetry, health checks, auto-restart & SSE logs
│   └── schemas.py           # Pydantic request/response models
├── frontend/
│   ├── index.html           # Visual switchboard shell, inspector drawer & log console
│   ├── styles.css           # Monochrome switchboard styling & responsive layout
│   ├── app.js               # Canvas interactions, SVG Bezier wiring, SSE streaming & shortcuts
│   └── logo.png             # App emblem
├── assets/
│   ├── logo.png             # Statik logo
│   ├── statik-preview.png   # Main switchboard canvas preview
│   ├── statik-inspector.png # Right-side Node Inspector preview
│   └── statik-scanned.png   # Local Folder Scanner preview
├── tests/
│   └── test_statik_ctl.py   # Automated test suite (15 passing tests)
├── statik.py                # Single-command Windows launcher with port check & browser open
├── requirements.txt         # Python dependencies
├── LICENSE                  # MIT License
└── README.md                # Project documentation & local setup instructions
```

---

## 🧩 Architecture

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

## 🚀 Quick Start (Run Locally on Windows)

Follow these steps to clone and run Statik locally on your machine.

### 1. Prerequisites
- **Python 3.10+** installed ([python.org](https://www.python.org/downloads/))
- **Git** installed ([git-scm.com](https://git-scm.com/))

### 2. Clone the Repository
```powershell
git clone https://github.com/syedhaziqzia/statik-ctl.git
cd statik-ctl
```

### 3. Set Up a Virtual Environment (Optional)

You can run Statik inside an isolated virtual environment or directly with your system Python:

#### Option A: With a Virtual Environment (Recommended)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
> If PowerShell blocks script activation, allow local scripts once:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

#### Option B: Without a Virtual Environment (Direct Run)
Skip Option A and install dependencies directly with your system Python.

### 4. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 5. Launch Statik
```powershell
python statik.py
```
Statik verifies port `8000` is free, starts the local server, and opens **[http://127.0.0.1:8000](http://127.0.0.1:8000)** automatically.

| Launch Command | Purpose |
| :--- | :--- |
| `python statik.py --port 8001` | Run on a custom port |
| `python statik.py --no-browser` | Start without opening a browser tab |
| `uvicorn backend.main:app --reload --port 8000` | Run in development mode with auto-reload |

> **💡 Quick Test:** On first launch, press **`B`** (or click **Boot**) to start the seeded 3-service demo stack, then press **`L`** to watch live logs stream in real time!

---

## 🔌 API Reference

Interactive Swagger docs are available at **[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)** while Statik is running.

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

## 🔒 Local-First &amp; Security

- **Localhost-only by default:** Binds strictly to `127.0.0.1`, restricts CORS to loopback origins, and limits HTTP health checks to `localhost` / `127.0.0.1` / `[::1]` with no external redirects.
- **Secrets stay untouched:** The folder scanner reads `.env` variable names only — secret values are never read, logged, or stored.
- **Zero cloud or telemetry:** All state lives in a local SQLite database (`statik.db`, or a custom path via `STATIK_DB_PATH`) with no external CDNs, analytics, or outbound network calls.

---

## 🧪 Running the Automated Test Suite

Verify workspace persistence, folder detection, dependency ordering, and process lifecycle:

```powershell
python -m pytest -v
```
*All 15 automated tests execute locally to confirm engine readiness.*

---

## 📄 License

MIT License © 2026 Syed Haziq Zia Naqvi. See [LICENSE](LICENSE) for details.
