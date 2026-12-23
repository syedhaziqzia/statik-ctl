"""Comprehensive pytest suite for the Statik backend."""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient

from backend.db import Database
from backend.detector import DetectorError, scan_workspace_path
from backend.main import create_app
from backend.schemas import EdgeCreate, LayoutUpdateRequest, NodeCreate, NodePositionUpdate, WorkspaceCreate


def _parse_sse_events(raw_text: str) -> list[dict]:
    """Parse SSE text frames into JSON log entry payloads."""
    events: list[dict] = []
    for block in raw_text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: ") :]))
    return events


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def client(tmp_path: Path):
    """Provide an isolated Statik TestClient backed by a temp SQLite database."""
    db_file = tmp_path / "statik_test.db"
    application = create_app(db_path=db_file, frontend_dir=tmp_path / "no_frontend")
    with TestClient(application) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# 1. Database CRUD & Seeded Demo Workspace Tests
# ---------------------------------------------------------------------------


def test_db_seeds_demo_workspace_and_crud(tmp_path: Path):
    db = Database(db_path=tmp_path / "crud.db")
    db.init_db(seed_demo=True)

    workspaces = db.list_workspaces()
    assert len(workspaces) == 1
    demo = workspaces[0]
    assert demo["name"] == "Demo Workspace"
    assert demo["is_demo"] is True
    assert len(demo["nodes"]) == 3
    assert len(demo["edges"]) == 2

    # Create a custom workspace with nodes and an edge
    created = db.create_workspace(
        WorkspaceCreate(
            name="My Statik Project",
            root_path=str(tmp_path),
            description="Test project",
            nodes=[
                NodeCreate(
                    id="api-1",
                    name="API Server",
                    kind="fastapi",
                    command="python -c \"print('api')\"",
                    port=9001,
                    x=10.0,
                    y=20.0,
                ),
                NodeCreate(
                    id="web-1",
                    name="Web UI",
                    kind="static",
                    command="python -m http.server 9002",
                    port=9002,
                    x=300.0,
                    y=20.0,
                ),
            ],
            edges=[
                EdgeCreate(
                    source_node_id="web-1",
                    target_node_id="api-1",
                    label="fetches",
                    kind="http",
                )
            ],
        )
    )

    assert created["name"] == "My Statik Project"
    assert len(created["nodes"]) == 2
    assert len(created["edges"]) == 1

    # Update layout coordinates
    updated = db.update_layout(
        created["id"],
        LayoutUpdateRequest(
            nodes=[
                NodePositionUpdate(id="api-1", x=150.5, y=225.0),
                NodePositionUpdate(id="web-1", x=550.0, y=225.0),
            ]
        ),
    )
    assert updated is not None
    coords = {n["id"]: (n["x"], n["y"]) for n in updated["nodes"]}
    assert coords["api-1"] == (150.5, 225.0)
    assert coords["web-1"] == (550.0, 225.0)

    # Add and delete a node
    extra = db.create_node(
        created["id"],
        NodeCreate(name="Worker", kind="script", command="python -c \"print(1)\""),
    )
    assert db.get_node(extra["id"]) is not None
    assert db.delete_node(extra["id"]) is True
    assert db.get_node(extra["id"]) is None

    # Delete workspace (cascades nodes and edges)
    assert db.delete_workspace(created["id"]) is True
    assert db.get_workspace(created["id"]) is None
    assert db.get_node("api-1") is None


def test_api_workspace_crud_and_layout(client: TestClient, tmp_path: Path):
    # Demo workspace is seeded on first run
    resp = client.get("/api/workspaces")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["name"] == "Demo Workspace"

    # Create workspace via API
    create_resp = client.post(
        "/api/workspaces",
        json={
            "name": "Local Switchboard",
            "root_path": str(tmp_path),
            "nodes": [
                {
                    "id": "svc-a",
                    "name": "Service A",
                    "kind": "python",
                    "command": "python -u -c \"print('hello')\"",
                    "x": 50,
                    "y": 60,
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    ws = create_resp.json()
    ws_id = ws["id"]
    assert ws["name"] == "Local Switchboard"
    assert len(ws["nodes"]) == 1

    # Update layout
    layout_resp = client.put(
        f"/api/workspaces/{ws_id}/layout",
        json={"nodes": [{"id": "svc-a", "x": 420.0, "y": 310.0}]},
    )
    assert layout_resp.status_code == 200
    assert layout_resp.json()["nodes"][0]["x"] == 420.0
    assert layout_resp.json()["nodes"][0]["y"] == 310.0

    # Invalid node in layout returns graceful JSON error
    bad_layout = client.put(
        f"/api/workspaces/{ws_id}/layout",
        json={"nodes": [{"id": "does-not-exist", "x": 1, "y": 2}]},
    )
    assert bad_layout.status_code == 400
    assert bad_layout.json()["code"] == "NODE_NOT_IN_WORKSPACE"


# ---------------------------------------------------------------------------
# 2. Detector Tests on Temp Directories
# ---------------------------------------------------------------------------


def test_detector_full_stack_temp_dir(tmp_path: Path):
    repo = tmp_path / "sample-app"
    repo.mkdir()

    # .git metadata
    git_dir = repo / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git_dir / "config").write_text(
        '[remote "origin"]\n\turl = https://github.com/example/sample-app.git\n',
        encoding="utf-8",
    )

    # .env file (ensure values are never leaked)
    (repo / ".env").write_text(
        "DATABASE_URL=sqlite:///local.db\nSECRET_TOKEN=top_secret_value_123\n",
        encoding="utf-8",
    )

    # Python / FastAPI backend
    backend_dir = repo / "backend"
    backend_dir.mkdir()
    (backend_dir / "__init__.py").write_text("", encoding="utf-8")
    (backend_dir / "requirements.txt").write_text("fastapi>=0.115\nuvicorn\n", encoding="utf-8")
    (backend_dir / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8"
    )

    # Node / Vite frontend
    frontend_dir = repo / "frontend"
    frontend_dir.mkdir()
    (frontend_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "sample-web",
                "scripts": {"dev": "vite --port 5174", "build": "vite build"},
                "devDependencies": {"vite": "^5.0.0"},
            }
        ),
        encoding="utf-8",
    )

    # Static HTML folder
    docs_dir = repo / "docs"
    docs_dir.mkdir()
    (docs_dir / "index.html").write_text("<html><body>Docs</body></html>", encoding="utf-8")

    # Scripts folder
    scripts_dir = repo / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "deploy.ps1").write_text("Write-Host 'Deploying'\n", encoding="utf-8")
    (scripts_dir / "seed.py").write_text("print('seeding')\n", encoding="utf-8")

    result = scan_workspace_path(str(repo))

    assert result.suggested_name == "sample-app"
    assert result.detected.git.present is True
    assert result.detected.git.branch == "main"
    assert result.detected.git.remote == "https://github.com/example/sample-app.git"

    # Env keys captured, secret values NOT exposed
    assert len(result.detected.env_files) == 1
    assert result.detected.env_files[0].keys == ["DATABASE_URL", "SECRET_TOKEN"]
    serialized = json.dumps(result.model_dump())
    assert "top_secret_value_123" not in serialized

    kinds = {n.kind for n in result.nodes}
    assert {"fastapi", "vite", "static", "script"}.issubset(kinds)
    assert any(n.kind == "vite" and n.port == 5174 for n in result.nodes)
    assert any(n.kind == "fastapi" and "backend.main:app" in n.command for n in result.nodes)
    assert len(result.edges) >= 1


def test_detector_api_and_graceful_windows_path_errors(client: TestClient, tmp_path: Path):
    # Scan valid directory and persist workspace
    (tmp_path / "index.html").write_text("<h1>Hello Statik</h1>", encoding="utf-8")
    resp = client.post(
        "/api/workspaces/scan",
        json={"path": f'"{tmp_path}"', "create_workspace": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "static" in body["detected"]["stacks"]
    assert body["workspace"] is not None
    assert body["workspace"]["root_path"] == str(tmp_path.resolve())

    # Invalid Windows path characters
    bad_chars = client.post("/api/workspaces/scan", json={"path": r"C:\invalid|path*name"})
    assert bad_chars.status_code == 400
    assert bad_chars.json()["code"] == "INVALID_PATH"

    # Missing directory
    missing = client.post(
        "/api/workspaces/scan", json={"path": str(tmp_path / "definitely_missing_dir")}
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "PATH_NOT_FOUND"

    # File instead of directory
    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("hi", encoding="utf-8")
    not_dir = client.post("/api/workspaces/scan", json={"path": str(file_path)})
    assert not_dir.status_code == 400
    assert not_dir.json()["code"] == "NOT_A_DIRECTORY"


# ---------------------------------------------------------------------------
# 3. Process Manager: Start, Stop, Tree Kill, Log Capture, Port Conflicts
# ---------------------------------------------------------------------------


def test_process_start_log_capture_and_clean_tree_stop(client: TestClient, tmp_path: Path):
    # Spawn a parent Python process that spawns a child sleeper and prints stdout + stderr
    child_pid_file = tmp_path / "child.pid"
    script_file = tmp_path / "parent_worker.py"
    script_file.write_text(
        "import subprocess, sys, time\n"
        f"child = subprocess.Popen([sys.executable, '-u', '-c', 'import time; time.sleep(60)'])\n"
        f"open(r'{child_pid_file}', 'w').write(str(child.pid))\n"
        "print('STATIK_STDOUT_READY', flush=True)\n"
        "print('STATIK_STDERR_LINE', file=sys.stderr, flush=True)\n"
        "while True:\n"
        "    time.sleep(0.5)\n",
        encoding="utf-8",
    )

    ws_resp = client.post(
        "/api/workspaces",
        json={
            "name": "Process Test",
            "root_path": str(tmp_path),
            "nodes": [
                {
                    "id": "proc-tree-node",
                    "name": "Tree Worker",
                    "kind": "python",
                    "command": f'python -u "{script_file}"',
                    "cwd": str(tmp_path),
                }
            ],
        },
    )
    assert ws_resp.status_code == 201

    start_resp = client.post("/api/nodes/proc-tree-node/start")
    assert start_resp.status_code == 200
    started = start_resp.json()
    assert started["running"] is True
    assert started["state"] == "running"
    parent_pid = started["pid"]
    assert parent_pid is not None and psutil.pid_exists(parent_pid)

    # Wait briefly for child PID file and stdout/stderr capture
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not child_pid_file.exists():
        time.sleep(0.1)
    assert child_pid_file.exists(), "Child process did not start in time"
    child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
    assert psutil.pid_exists(child_pid)

    # Poll SSE log snapshot until expected lines arrive
    captured_lines: list[tuple[str, str]] = []
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        sse_resp = client.get("/api/nodes/proc-tree-node/logs?tail=50&follow=false")
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers["content-type"]
        events = _parse_sse_events(sse_resp.text)
        captured_lines = [(e["stream"], e["line"]) for e in events]
        if ("stdout", "STATIK_STDOUT_READY") in captured_lines and (
            "stderr",
            "STATIK_STDERR_LINE",
        ) in captured_lines:
            break
        time.sleep(0.1)

    assert ("stdout", "STATIK_STDOUT_READY") in captured_lines
    assert ("stderr", "STATIK_STDERR_LINE") in captured_lines

    # Check status endpoint (including live CPU/RAM telemetry)
    status_resp = client.get("/api/nodes/proc-tree-node/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["running"] is True
    assert status_data["pid"] == parent_pid
    assert isinstance(status_data["cpu_percent"], (int, float))
    assert isinstance(status_data["memory_mb"], (int, float))
    assert status_data["memory_mb"] > 0

    # Stop node and verify BOTH parent and child processes are terminated
    stop_resp = client.post("/api/nodes/proc-tree-node/stop")
    assert stop_resp.status_code == 200
    assert stop_resp.json()["running"] is False
    assert stop_resp.json()["state"] == "stopped"

    # Give OS a brief moment to clean up process table entries
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and (
        psutil.pid_exists(parent_pid) or psutil.pid_exists(child_pid)
    ):
        time.sleep(0.1)

    assert not psutil.pid_exists(parent_pid)
    assert not psutil.pid_exists(child_pid)


def test_port_conflict_missing_binary_and_invalid_cwd(client: TestClient, tmp_path: Path):
    occupied_port = _get_free_port()
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", occupied_port))
    blocker.listen(1)

    try:
        client.post(
            "/api/workspaces",
            json={
                "name": "Error Cases",
                "root_path": str(tmp_path),
                "nodes": [
                    {
                        "id": "port-node",
                        "name": "Port Conflicted",
                        "kind": "python",
                        "command": "python -u -c \"import time; time.sleep(5)\"",
                        "cwd": str(tmp_path),
                        "port": occupied_port,
                    },
                    {
                        "id": "bad-bin-node",
                        "name": "Missing Binary",
                        "kind": "custom",
                        "command": "statik_nonexistent_binary_xyz_999 --run",
                        "cwd": str(tmp_path),
                    },
                    {
                        "id": "bad-cwd-node",
                        "name": "Bad CWD",
                        "kind": "python",
                        "command": "python -c \"print(1)\"",
                        "cwd": str(tmp_path / "missing_subdir"),
                    },
                ],
            },
        )

        # Status detects port conflict before launch
        st = client.get("/api/nodes/port-node/status")
        assert st.status_code == 200
        assert st.json()["port_conflict"] is True
        assert st.json()["state"] == "conflict"

        # Starting returns HTTP 409 JSON
        start_conflict = client.post("/api/nodes/port-node/start")
        assert start_conflict.status_code == 409
        assert start_conflict.json()["code"] == "PORT_CONFLICT"

        # Missing binary returns HTTP 400 JSON
        start_bad_bin = client.post("/api/nodes/bad-bin-node/start")
        assert start_bad_bin.status_code == 400
        assert start_bad_bin.json()["code"] == "BINARY_NOT_FOUND"

        # Invalid CWD returns HTTP 400 JSON
        start_bad_cwd = client.post("/api/nodes/bad-cwd-node/start")
        assert start_bad_cwd.status_code == 400
        assert start_bad_cwd.json()["code"] == "INVALID_CWD"
    finally:
        blocker.close()


def test_workspace_boot_shutdown_and_demo_workspace(client: TestClient):
    # Boot the built-in Demo Workspace
    boot_resp = client.post("/api/workspaces/demo-workspace/boot")
    assert boot_resp.status_code == 200
    boot_data = boot_resp.json()
    assert boot_data["ok"] is True
    assert boot_data["succeeded"] == 3
    assert boot_data["failed"] == 0

    try:
        # Verify demo-echo emits live heartbeat log lines
        deadline = time.monotonic() + 5.0
        found_echo = False
        while time.monotonic() < deadline:
            logs_resp = client.get("/api/nodes/demo-echo/logs?tail=20&follow=false")
            assert logs_resp.status_code == 200
            events = _parse_sse_events(logs_resp.text)
            if any("Statik Demo Worker" in e["line"] for e in events):
                found_echo = True
                break
            time.sleep(0.15)
        assert found_echo is True
    finally:
        # Shut down the entire Demo Workspace cleanly
        shut_resp = client.post("/api/workspaces/demo-workspace/shutdown")
        assert shut_resp.status_code == 200
        shut_data = shut_resp.json()
        assert shut_data["ok"] is True
        assert shut_data["succeeded"] == 3

    for nid in ("demo-api", "demo-frontend", "demo-echo"):
        st = client.get(f"/api/nodes/{nid}/status").json()
        assert st["running"] is False


def test_optional_frontend_static_mount(tmp_path: Path):
    fe_dir = tmp_path / "frontend"
    fe_dir.mkdir()
    (fe_dir / "index.html").write_text("<!doctype html><title>Statik UI</title>", encoding="utf-8")

    application = create_app(db_path=tmp_path / "fe.db", frontend_dir=fe_dir)
    with TestClient(application) as c:
        root_resp = c.get("/")
        assert root_resp.status_code == 200
        assert "Statik UI" in root_resp.text

        health_resp = c.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"service": "Statik", "status": "ok"}
