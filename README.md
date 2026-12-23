<div align="center">

<img src="assets/logo.png" alt="Statik Logo" width="120" />

# Statik

### Visual Workspace &amp; Local Process Switchboard

**Map, boot, and monitor your entire local dev stack from one dark, minimal canvas.**<br/>
Draggable service nodes · animated dependency wires · live CPU/RAM sparklines · real-time SSE logs.

<br/>

<img src="https://img.shields.io/badge/tests-8%20passing-22c55e?style=flat&logo=pytest&logoColor=white" alt="Tests" />
<img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat&logo=fastapi&logoColor=white" alt="FastAPI" />
<img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat&logo=python&logoColor=white" alt="Python" />
<img src="https://img.shields.io/badge/SQLite-local--first-003B57?style=flat&logo=sqlite&logoColor=white" alt="SQLite" />
<img src="https://img.shields.io/badge/JavaScript-vanilla%20%C2%B7%20zero%20build-F7DF1E?style=flat&logo=javascript&logoColor=black" alt="Vanilla JS" />
<img src="https://img.shields.io/badge/Windows-first-0078D4?style=flat&logo=windows&logoColor=white" alt="Windows" />
<img src="https://img.shields.io/badge/license-MIT-8b5cf6?style=flat" alt="License" />

<br/>

[Features](#-features) · [Quickstart](#-quickstart) · [Architecture](#-architecture) · [API](#-api-reference) · [Testing](#-testing) · [License](#-license)

</div>

---

<!--
## Preview
Add a screenshot or GIF at assets/statik-preview.gif, then uncomment:
<p align="center"><img src="assets/statik-preview.gif" alt="Statik preview" width="900" /></p>
-->

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### 🧩 Visual Canvas
Drag-and-drop service cards on a `#0a0a0a` dot-grid canvas. Positions persist to SQLite. Pan the background and fit everything to view in one click.

</td>
<td width="50%" valign="top">

### 🔌 Live Dependency Wires
Animated SVG Bezier wires between services: **green pulse** when running, **amber** while starting, **red** on a crash or port conflict.

</td>
</tr>
<tr>
<td valign="top">

### ⚡ One-Click Boot &amp; Shutdown
Start or stop a whole workspace in dependency order. Each card has Start / Stop / Restart, a PID badge, a port link, and CPU/RAM sparklines.

</td>
<td valign="top">

### 🪟 Clean Windows Process Control
Stops the full process tree with `psutil`, falling back to `taskkill /T /F`. No orphaned dev servers holding your ports.

</td>
</tr>
<tr>
<td valign="top">

### 🔍 Folder Scanner
Point Statik at a project folder to detect **Python/FastAPI**, **Node/Vite**, **static HTML**, `.git` info, `.env` keys (never values), and scripts. Pasted Windows paths in quotes work too.

</td>
<td valign="top">

### 📜 Live Log Drawer
`stdout` / `stderr` streamed over Server-Sent Events, with a tab per service, a resizable drawer, auto-scroll, and a clear button.

</td>
</tr>
</table>

> [!TIP]
> A safe **Demo Workspace** (mock API, static frontend, echo worker) is created on first run, so you can click **Boot Workspace** right after cloning.

---

## 🚀 Quickstart

**Requires:** Python 3.10+ on Windows. No Docker, no external database, no paid APIs.

```powershell
# 1. Clone
git clone https://github.com/syedhaziqzia/statik-ctl.git
cd statik-ctl

# 2. (Optional) virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run
uvicorn backend.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** for the app, or **http://127.0.0.1:8000/docs** for the interactive API docs.

---

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph UI["🖥️ Frontend · vanilla HTML/CSS/JS"]
        Canvas["Canvas<br/>nodes + Bezier wires"]
        Drawer["Log drawer<br/>EventSource"]
        Scan["Scan modal"]
    end

    subgraph API["⚙️ Backend · FastAPI"]
        Main["main.py<br/>routes + JSON errors"]
        DB["db.py<br/>sqlite3"]
        Det["detector.py<br/>stack scanner"]
        PM["process_manager.py<br/>subprocess + psutil"]
    end

    subgraph Host["🪟 Windows host"]
        SQL[("statik.db")]
        Procs["Local processes"]
        FS["Project folders"]
    end

    Canvas -- "REST" --> Main
    Scan -- "POST /scan" --> Main
    Drawer -. "SSE" .-> Main
    Main --> DB --> SQL
    Main --> Det --> FS
    Main --> PM --> Procs
```

### How a boot works

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant UI as Statik UI
    participant API as FastAPI
    participant PM as ProcessManager
    participant OS as Windows

    U->>UI: Click "Boot Workspace"
    UI->>API: POST /api/workspaces/{id}/boot
    API->>API: Sort nodes by dependency
    loop each auto-start node
        API->>PM: start_node()
        PM->>PM: Check cwd, binary, port
        PM->>OS: Popen (new process group)
        OS-->>PM: PID + stdout/stderr pipes
    end
    API-->>UI: Per-node results
    loop every 2s
        UI->>API: GET /api/nodes/{id}/status
        API-->>UI: state, PID, CPU %, RAM MB
    end
    PM-->>UI: Log lines over SSE
```

### Node lifecycle

```mermaid
stateDiagram-v2
    [*] --> stopped
    stopped --> running: start
    stopped --> conflict: port already taken
    conflict --> running: port freed + start
    running --> stopped: stop (tree kill)
    running --> crashed: non-zero exit
    crashed --> running: restart
```

### Project structure

```text
statik-ctl/
├── assets/                  # Logo and screenshots
├── backend/
│   ├── main.py              # FastAPI app, CORS, routes, serves frontend/
│   ├── db.py                # SQLite schema + Demo Workspace seed
│   ├── detector.py          # Folder / stack scanner
│   ├── process_manager.py   # Process spawn, tree kill, ports, log buffers
│   └── schemas.py           # Pydantic models
├── frontend/
│   ├── index.html           # App shell + scan modal
│   ├── styles.css           # Dark monochrome theme
│   ├── app.js               # Canvas, wires, sparklines, SSE
│   └── logo.png             # Navbar logo + favicon
├── tests/
│   └── test_statik_ctl.py   # Pytest suite
├── requirements.txt
├── LICENSE
└── README.md
```

---

## 📡 API Reference

Errors always come back as JSON: `{"error": "...", "code": "...", "detail": ...}`

<details open>
<summary><b>Workspaces</b></summary>

| Method | Endpoint | Description |
| :----- | :------- | :---------- |
| `GET` | `/api/workspaces` | List workspaces with their nodes and edges |
| `GET` | `/api/workspaces/{id}` | Get one workspace |
| `POST` | `/api/workspaces` | Create a workspace (optionally with nodes and edges) |
| `DELETE` | `/api/workspaces/{id}` | Stop its processes and delete it |
| `POST` | `/api/workspaces/scan` | Scan a folder; `create_workspace: true` saves it |
| `PUT` | `/api/workspaces/{id}/layout` | Save node positions (and optionally edges) |
| `POST` | `/api/workspaces/{id}/boot` | Start auto-start nodes in dependency order |
| `POST` | `/api/workspaces/{id}/shutdown` | Stop all nodes in reverse order |
| `POST` | `/api/workspaces/{id}/nodes` | Add a node |

</details>

<details open>
<summary><b>Nodes</b></summary>

| Method | Endpoint | Description |
| :----- | :------- | :---------- |
| `POST` | `/api/nodes/{id}/start` | Start a node (checks cwd, binary, port) |
| `POST` | `/api/nodes/{id}/stop` | Stop the node's whole process tree |
| `GET` | `/api/nodes/{id}/status` | State, PID, uptime, port conflict, `cpu_percent`, `memory_mb` |
| `GET` | `/api/nodes/{id}/logs` | Live SSE log stream (`?tail=100&follow=true`) |
| `DELETE` | `/api/nodes/{id}` | Stop and remove a node |

</details>

<details>
<summary><b>Error codes</b></summary>

| Code | HTTP | When |
| :--- | :--: | :--- |
| `PORT_CONFLICT` | 409 | The node's port is already in use |
| `BINARY_NOT_FOUND` | 400 | The command's executable isn't on PATH |
| `INVALID_CWD` | 400 | The working directory doesn't exist |
| `INVALID_PATH` | 400 | The scan path has invalid Windows characters |
| `PATH_NOT_FOUND` | 404 | The scan folder doesn't exist |
| `VALIDATION_ERROR` | 422 | The request body is malformed |

</details>

---

## 🧪 Testing

```powershell
python -m pytest -v
```

The suite covers SQLite CRUD, scanning temp folders, starting/stopping real process trees, capturing logs, and error handling for port conflicts, missing binaries, and bad paths.

---

## 🛠 Tech Stack

| Layer | Tools |
| :---- | :---- |
| Backend | FastAPI, Uvicorn, Pydantic v2 |
| Processes | `subprocess`, `psutil`, `taskkill` fallback |
| Storage | `sqlite3` (standard library) |
| Frontend | Vanilla HTML / CSS / JS, SVG, EventSource |
| Tests | pytest, httpx |

---

## 📄 License

Released under the [MIT License](LICENSE).

<div align="center">
<sub>Built by <a href="https://github.com/syedhaziqzia">Syed Haziq Zia Naqvi</a></sub>
</div>
