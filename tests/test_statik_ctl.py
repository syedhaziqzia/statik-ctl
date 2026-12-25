"""Comprehensive pytest suite for the Statik backend."""

from __future__ import annotations

import json
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient

from backend.db import Database, REPO_ROOT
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
    with TestClient(application, base_url="http://127.0.0.1") as test_client:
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
    # If the user already has the Demo Workspace running on 18101/18102,
    # remap the test DB's demo nodes to free ports so pytest stays isolated.
    ws_data = client.get("/api/workspaces/demo-workspace").json()
    for node in ws_data["nodes"]:
        port = node.get("port")
        if port is not None:
            st = client.get(f"/api/nodes/{node['id']}/status").json()
            if st["port_in_use"]:
                new_port = _get_free_port()
                updated_cmd = node["command"].replace(str(port), str(new_port))
                upd = client.put(
                    f"/api/nodes/{node['id']}",
                    json={"port": new_port, "command": updated_cmd},
                )
                assert upd.status_code == 200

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
    with TestClient(application, base_url="http://127.0.0.1") as c:
        root_resp = c.get("/")
        assert root_resp.status_code == 200
        assert "Statik UI" in root_resp.text

        health_resp = c.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"service": "Statik", "status": "ok"}


# ---------------------------------------------------------------------------
# 4. v0.2 Features: Node Editing, Edge CRUD, Migrations, Health, Auto-Restart, CLI
# ---------------------------------------------------------------------------


def test_put_node_edit_and_clear_optional_fields(client: TestClient, tmp_path: Path):
    ws_resp = client.post(
        "/api/workspaces",
        json={
            "name": "Edit Node WS",
            "root_path": str(tmp_path),
            "nodes": [
                {
                    "id": "edit-node-1",
                    "name": "Initial API",
                    "kind": "fastapi",
                    "command": "python -c \"print('v1')\"",
                    "cwd": str(tmp_path),
                    "port": 19101,
                    "env": {"APP_ENV": "dev"},
                    "health_url": "/health",
                    "auto_restart": True,
                }
            ],
        },
    )
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]

    # Update fields via PUT /api/nodes/{id}
    upd_resp = client.put(
        "/api/nodes/edit-node-1",
        json={
            "name": "Updated API",
            "kind": "api",
            "command": "python -u -c \"print('v2')\"",
            "port": 19102,
            "env": {"APP_ENV": "staging", "LOG_LEVEL": "debug"},
            "health_url": "/readyz",
            "auto_restart": False,
            "auto_start": False,
        },
    )
    assert upd_resp.status_code == 200
    updated = upd_resp.json()
    assert updated["name"] == "Updated API"
    assert updated["kind"] == "api"
    assert updated["command"] == "python -u -c \"print('v2')\""
    assert updated["port"] == 19102
    assert updated["env"] == {"APP_ENV": "staging", "LOG_LEVEL": "debug"}
    assert updated["health_url"] == "/readyz"
    assert updated["auto_restart"] is False
    assert updated["auto_start"] is False

    # Clear optional fields (port, health_url) with explicit null while preserving others
    clear_resp = client.put(
        "/api/nodes/edit-node-1",
        json={
            "port": None,
            "health_url": None,
            "auto_restart": True,
        },
    )
    assert clear_resp.status_code == 200
    cleared = clear_resp.json()
    assert cleared["port"] is None
    assert cleared["health_url"] is None
    assert cleared["auto_restart"] is True
    assert cleared["name"] == "Updated API"
    assert cleared["command"] == "python -u -c \"print('v2')\""
    assert cleared["env"] == {"APP_ENV": "staging", "LOG_LEVEL": "debug"}

    # Verify persistence via workspace fetch
    ws_fetch = client.get(f"/api/workspaces/{ws_id}")
    assert ws_fetch.status_code == 200
    persisted_node = ws_fetch.json()["nodes"][0]
    assert persisted_node["port"] is None
    assert persisted_node["health_url"] is None
    assert persisted_node["auto_restart"] is True

    # Non-existent node returns 404
    missing = client.put("/api/nodes/does-not-exist", json={"name": "Nope"})
    assert missing.status_code == 404


def test_edges_create_validation_and_delete(client: TestClient, tmp_path: Path):
    ws1 = client.post(
        "/api/workspaces",
        json={
            "name": "Edge WS 1",
            "root_path": str(tmp_path),
            "nodes": [
                {"id": "edge-n1", "name": "Frontend", "kind": "vite", "command": "python -c \"print(1)\""},
                {"id": "edge-n2", "name": "Backend", "kind": "fastapi", "command": "python -c \"print(2)\""},
            ],
        },
    ).json()
    ws2 = client.post(
        "/api/workspaces",
        json={
            "name": "Edge WS 2",
            "root_path": str(tmp_path),
            "nodes": [
                {"id": "edge-n3", "name": "Other Service", "kind": "service", "command": "python -c \"print(3)\""},
            ],
        },
    ).json()

    # Create valid edge
    create_resp = client.post(
        f"/api/workspaces/{ws1['id']}/edges",
        json={
            "source_node_id": "edge-n1",
            "target_node_id": "edge-n2",
            "label": "calls API",
            "kind": "http",
        },
    )
    assert create_resp.status_code == 201
    edge = create_resp.json()
    assert edge["workspace_id"] == ws1["id"]
    assert edge["source_node_id"] == "edge-n1"
    assert edge["target_node_id"] == "edge-n2"
    assert edge["label"] == "calls API"
    assert edge["kind"] == "http"

    # Reject self-loop
    self_loop = client.post(
        f"/api/workspaces/{ws1['id']}/edges",
        json={
            "source_node_id": "edge-n1",
            "target_node_id": "edge-n1",
            "label": "self",
        },
    )
    assert self_loop.status_code == 400
    assert self_loop.json()["code"] == "SELF_LOOP_EDGE"

    # Reject cross-workspace node
    cross_ws = client.post(
        f"/api/workspaces/{ws1['id']}/edges",
        json={
            "source_node_id": "edge-n1",
            "target_node_id": "edge-n3",
            "label": "cross",
        },
    )
    assert cross_ws.status_code == 400
    assert cross_ws.json()["code"] == "INVALID_EDGE"

    # Reject unknown node
    unknown_node = client.post(
        f"/api/workspaces/{ws1['id']}/edges",
        json={
            "source_node_id": "edge-n1",
            "target_node_id": "ghost-node",
            "label": "ghost",
        },
    )
    assert unknown_node.status_code == 400
    assert unknown_node.json()["code"] == "INVALID_EDGE"

    # Verify edge is present, then delete it
    ws1_after = client.get(f"/api/workspaces/{ws1['id']}").json()
    assert any(e["id"] == edge["id"] for e in ws1_after["edges"])

    del_resp = client.delete(f"/api/edges/{edge['id']}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    ws1_final = client.get(f"/api/workspaces/{ws1['id']}").json()
    assert all(e["id"] != edge["id"] for e in ws1_final["edges"])

    # Deleting non-existent edge returns 404
    del_again = client.delete(f"/api/edges/{edge['id']}")
    assert del_again.status_code == 404


def test_legacy_sqlite_schema_migration(tmp_path: Path):
    legacy_db = tmp_path / "legacy_v01.db"
    now = "2026-01-01T00:00:00+00:00"

    # Build a v0.1 SQLite schema without health_url or auto_restart columns
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE workspaces (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            root_path TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            is_demo INTEGER NOT NULL DEFAULT 0,
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE nodes (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'service',
            command TEXT NOT NULL DEFAULT '',
            cwd TEXT NOT NULL DEFAULT '',
            port INTEGER,
            env_json TEXT NOT NULL DEFAULT '{}',
            x REAL NOT NULL DEFAULT 0.0,
            y REAL NOT NULL DEFAULT 0.0,
            auto_start INTEGER NOT NULL DEFAULT 1,
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );

        CREATE TABLE edges (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            source_node_id TEXT NOT NULL,
            target_node_id TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'dependency'
        );
        """
    )
    conn.execute(
        "INSERT INTO workspaces VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("demo-workspace", "Demo Workspace", str(tmp_path), "Legacy demo", 1, "{}", now, now),
    )
    conn.execute(
        "INSERT INTO workspaces VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("ws-legacy", "Legacy App", str(tmp_path), "Existing user data", 0, "{}", now, now),
    )
    conn.execute(
        "INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "demo-api",
            "demo-workspace",
            "Demo Python API",
            "fastapi",
            "python -c \"print('demo')\"",
            str(tmp_path),
            18101,
            '{"STATIK_DEMO":"1"}',
            80.0,
            185.0,
            1,
            "{}",
            now,
            now,
        ),
    )
    conn.execute(
        "INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "legacy-node",
            "ws-legacy",
            "Legacy Worker",
            "script",
            "python -c \"print('legacy')\"",
            str(tmp_path),
            9090,
            '{"CUSTOM_KEY":"kept"}',
            120.0,
            240.0,
            1,
            '{"tier":"core"}',
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()

    # Run init_db() twice to confirm safe, idempotent migration with zero data loss
    db = Database(db_path=legacy_db)
    db.init_db(seed_demo=True)
    db.init_db(seed_demo=True)

    check_conn = sqlite3.connect(str(legacy_db))
    cols = {r[1] for r in check_conn.execute("PRAGMA table_info(nodes)").fetchall()}
    check_conn.close()
    assert "health_url" in cols
    assert "auto_restart" in cols

    # Verify custom data survived intact with safe defaults
    legacy_node = db.get_node("legacy-node")
    assert legacy_node is not None
    assert legacy_node["name"] == "Legacy Worker"
    assert legacy_node["port"] == 9090
    assert legacy_node["env"] == {"CUSTOM_KEY": "kept"}
    assert legacy_node["meta"] == {"tier": "core"}
    assert legacy_node["health_url"] is None
    assert legacy_node["auto_restart"] is False

    # Verify demo-api received the /health backfill
    demo_api = db.get_node("demo-api")
    assert demo_api is not None
    assert demo_api["health_url"] == "/health"
    assert demo_api["auto_restart"] is False


def test_http_health_check_lifecycle(client: TestClient, tmp_path: Path):
    port = _get_free_port()
    ready_flag = tmp_path / "ready.flag"
    server_script = tmp_path / "health_server.py"
    server_script.write_text(
        "import http.server, json\n"
        "from pathlib import Path\n"
        f"FLAG = Path(r'{ready_flag}')\n"
        "class Handler(http.server.BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        if self.path == '/health' and FLAG.exists():\n"
        "            self.send_response(200)\n"
        "            self.send_header('Content-Type', 'application/json')\n"
        "            self.end_headers()\n"
        "            self.wfile.write(json.dumps({'status': 'ok'}).encode())\n"
        "        else:\n"
        "            self.send_response(503)\n"
        "            self.end_headers()\n"
        "            self.wfile.write(b'starting')\n"
        "    def log_message(self, fmt, *args):\n"
        "        pass\n"
        f"http.server.ThreadingHTTPServer(('127.0.0.1', {port}), Handler).serve_forever()\n",
        encoding="utf-8",
    )

    ws_resp = client.post(
        "/api/workspaces",
        json={
            "name": "Health Check WS",
            "root_path": str(tmp_path),
            "nodes": [
                {
                    "id": "health-node",
                    "name": "Health API",
                    "kind": "fastapi",
                    "command": f'python -u "{server_script}"',
                    "cwd": str(tmp_path),
                    "port": port,
                    "health_url": "/health",
                }
            ],
        },
    )
    assert ws_resp.status_code == 201

    try:
        # Before start: health_status is "none"
        initial = client.get("/api/nodes/health-node/status").json()
        assert initial["health_url"] == "/health"
        assert initial["health_status"] == "none"

        # Immediately after start (503 / binding): enters "starting"
        started = client.post("/api/nodes/health-node/start").json()
        assert started["running"] is True
        assert started["health_status"] == "starting"
        assert started["state"] == "starting"

        # Flip server to 200 OK and wait for transition to "healthy"
        ready_flag.write_text("ok", encoding="utf-8")
        deadline = time.monotonic() + 5.0
        st = started
        while time.monotonic() < deadline:
            st = client.get("/api/nodes/health-node/status").json()
            if st["health_status"] == "healthy":
                break
            time.sleep(0.15)
        assert st["health_status"] == "healthy"
        assert st["state"] == "running"

        # Remove flag -> once previously healthy, failing probe becomes "unhealthy"
        ready_flag.unlink()
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            st = client.get("/api/nodes/health-node/status").json()
            if st["health_status"] == "unhealthy":
                break
            time.sleep(0.2)
        assert st["health_status"] == "unhealthy"
    finally:
        stopped = client.post("/api/nodes/health-node/stop").json()
        assert stopped["running"] is False
        assert stopped["health_status"] == "none"


def test_auto_restart_on_crash_and_clean_manual_stop(client: TestClient, tmp_path: Path):
    runs_file = tmp_path / "runs.txt"
    crash_script = tmp_path / "crash_once.py"
    crash_script.write_text(
        "import sys, time\n"
        "from pathlib import Path\n"
        f"RUNS = Path(r'{runs_file}')\n"
        "count = int(RUNS.read_text(encoding='utf-8').strip()) + 1 if RUNS.exists() else 1\n"
        "RUNS.write_text(str(count), encoding='utf-8')\n"
        "print(f'STATIK_RUN_{count}', flush=True)\n"
        "if count == 1:\n"
        "    print('Simulated crash on first boot', file=sys.stderr, flush=True)\n"
        "    sys.exit(1)\n"
        "while True:\n"
        "    time.sleep(0.2)\n",
        encoding="utf-8",
    )

    ws_resp = client.post(
        "/api/workspaces",
        json={
            "name": "Auto Restart WS",
            "root_path": str(tmp_path),
            "nodes": [
                {
                    "id": "restart-node",
                    "name": "Flaky Worker",
                    "kind": "worker",
                    "command": f'python -u "{crash_script}"',
                    "cwd": str(tmp_path),
                    "auto_restart": True,
                }
            ],
        },
    )
    assert ws_resp.status_code == 201

    try:
        start_resp = client.post("/api/nodes/restart-node/start")
        assert start_resp.status_code == 200
        first_pid = start_resp.json()["pid"]

        # Wait for crash + automatic restart (1s backoff + spawn)
        deadline = time.monotonic() + 6.0
        st = start_resp.json()
        while time.monotonic() < deadline:
            st = client.get("/api/nodes/restart-node/status").json()
            if st["running"] and st["restart_count"] >= 1:
                break
            time.sleep(0.15)

        assert st["running"] is True
        assert st["auto_restart"] is True
        assert st["restart_count"] >= 1
        restarted_pid = st["pid"]
        assert restarted_pid is not None
        assert restarted_pid != first_pid

        # Verify system log recorded auto-restart
        logs_resp = client.get("/api/nodes/restart-node/logs?tail=50&follow=false")
        assert logs_resp.status_code == 200
        events = _parse_sse_events(logs_resp.text)
        assert any("[Statik] Auto-restarting" in e["line"] for e in events)

        # Manual stop halts cleanly and must NOT trigger another restart
        runs_before_stop = int(runs_file.read_text(encoding="utf-8").strip())
        restarts_before_stop = st["restart_count"]
        stop_resp = client.post("/api/nodes/restart-node/stop")
        assert stop_resp.status_code == 200
        assert stop_resp.json()["running"] is False
        assert stop_resp.json()["state"] == "stopped"

        # Wait past the 1.0s auto-restart backoff window to confirm it stays stopped
        time.sleep(1.5)
        after_stop = client.get("/api/nodes/restart-node/status").json()
        assert after_stop["running"] is False
        assert after_stop["state"] == "stopped"
        assert after_stop["restart_count"] == restarts_before_stop
        assert int(runs_file.read_text(encoding="utf-8").strip()) == runs_before_stop
        assert not psutil.pid_exists(restarted_pid)
    finally:
        client.post("/api/nodes/restart-node/stop")


def test_statik_cli_launcher_help():
    proc = subprocess.run(
        [sys.executable, "statik.py", "--help"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert "Statik" in proc.stdout
    for flag in ("--host", "--port", "--reload", "--no-browser"):
        assert flag in proc.stdout


def test_put_workspace_rename_update_and_not_found(client: TestClient, tmp_path: Path):
    create_resp = client.post(
        "/api/workspaces",
        json={
            "name": "Original Stack",
            "description": "Initial description",
            "root_path": str(tmp_path),
            "nodes": [
                {
                    "id": "ws-upd-node",
                    "name": "Worker",
                    "kind": "python",
                    "command": "python -c \"print('ok')\"",
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    ws = create_resp.json()
    ws_id = ws["id"]

    # Rename workspace only (trims surrounding whitespace, preserves description/root_path/nodes)
    rename_resp = client.put(
        f"/api/workspaces/{ws_id}",
        json={"name": "  Renamed Stack  "},
    )
    assert rename_resp.status_code == 200
    renamed = rename_resp.json()
    assert renamed["name"] == "Renamed Stack"
    assert renamed["description"] == "Initial description"
    assert renamed["root_path"] == str(tmp_path)
    assert len(renamed["nodes"]) == 1

    # Partial update of description and root_path preserves renamed name
    new_root = tmp_path / "subdir"
    new_root.mkdir()
    upd_resp = client.put(
        f"/api/workspaces/{ws_id}",
        json={"description": "Updated description", "root_path": str(new_root)},
    )
    assert upd_resp.status_code == 200
    updated = upd_resp.json()
    assert updated["name"] == "Renamed Stack"
    assert updated["description"] == "Updated description"
    assert updated["root_path"] == str(new_root)

    # Confirm persistence via GET
    fetched = client.get(f"/api/workspaces/{ws_id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Renamed Stack"
    assert fetched.json()["description"] == "Updated description"
    assert fetched.json()["root_path"] == str(new_root)

    # Reject whitespace-only name
    blank_resp = client.put(f"/api/workspaces/{ws_id}", json={"name": "   "})
    assert blank_resp.status_code == 400
    assert blank_resp.json()["code"] == "INVALID_WORKSPACE"

    # Reject empty string name
    empty_resp = client.put(f"/api/workspaces/{ws_id}", json={"name": ""})
    assert empty_resp.status_code == 422

    # Missing workspace returns 404
    missing_resp = client.put(
        "/api/workspaces/nonexistent-workspace-id",
        json={"name": "Ghost Workspace"},
    )
    assert missing_resp.status_code == 404


# ---------------------------------------------------------------------------
# 5. Security Hardening & Bug-Fix Regression Tests
# ---------------------------------------------------------------------------


def test_security_host_and_origin_enforcement(client: TestClient):
    # Disallowed Host header (DNS rebinding protection)
    bad_host = client.get("/api/health", headers={"Host": "evil.example.com"})
    assert bad_host.status_code == 403
    assert bad_host.json()["code"] == "INVALID_HOST"

    # Cross-origin mutating request from another localhost port (CSRF protection)
    bad_origin_port = client.post(
        "/api/workspaces",
        json={"name": "Blocked WS"},
        headers={"Origin": "http://127.0.0.1:9999"},
    )
    assert bad_origin_port.status_code == 403
    assert bad_origin_port.json()["code"] == "CSRF_BLOCKED"

    # Cross-origin mutating request from external domain
    bad_origin_ext = client.post(
        "/api/workspaces",
        json={"name": "Blocked WS"},
        headers={"Origin": "https://attacker.example"},
    )
    assert bad_origin_ext.status_code == 403
    assert bad_origin_ext.json()["code"] == "CSRF_BLOCKED"

    # Same-origin mutating request succeeds
    ok = client.post(
        "/api/workspaces",
        json={"name": "Allowed WS"},
        headers={"Origin": "http://127.0.0.1"},
    )
    assert ok.status_code == 201


def test_detector_strips_git_credentials_blocks_external_gitdir_and_unsafe_scripts(tmp_path: Path):
    from backend.detector import _allocate_port, _strip_url_credentials

    # 1. Credential stripping in git remote URL
    assert (
        _strip_url_credentials("https://user:ghp_secret123@github.com/org/repo.git")
        == "https://github.com/org/repo.git"
    )
    assert (
        _strip_url_credentials("https://ghp_onlytoken@github.com/org/repo.git")
        == "https://github.com/org/repo.git"
    )

    repo = tmp_path / "cred-repo"
    repo.mkdir()
    git_dir = repo / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git_dir / "config").write_text(
        '[remote "origin"]\n\turl = https://alice:super_secret_pat@github.com/alice/app.git\n',
        encoding="utf-8",
    )
    # Unsafe script name containing shell metacharacter '&'
    (repo / "bad&script.bat").write_text("@echo off\n", encoding="utf-8")
    (repo / "safe.py").write_text("print('ok')\n", encoding="utf-8")

    result = scan_workspace_path(str(repo))
    assert result.detected.git.remote == "https://github.com/alice/app.git"
    assert "super_secret_pat" not in json.dumps(result.model_dump())
    script_names = {n.name for n in result.nodes if n.kind == "script"}
    assert "safe.py" in script_names
    assert "bad&script.bat" not in script_names

    # 2. External gitdir: target is not read
    outside = tmp_path / "outside-git"
    outside.mkdir()
    (outside / "HEAD").write_text("ref: refs/heads/leaked\n", encoding="utf-8")
    (outside / "config").write_text(
        '[remote "origin"]\n\turl = https://github.com/outside/secret.git\n',
        encoding="utf-8",
    )
    ext_repo = tmp_path / "ext-repo"
    ext_repo.mkdir()
    (ext_repo / ".git").write_text(f"gitdir: {outside}\n", encoding="utf-8")

    ext_result = scan_workspace_path(str(ext_repo))
    assert ext_result.detected.git.present is True
    assert ext_result.detected.git.branch is None
    assert ext_result.detected.git.remote is None

    # 3. Port allocation stays within valid TCP port range
    used = {65535}
    allocated = _allocate_port(65535, used)
    assert 1 <= allocated <= 65535


def test_rescan_same_folder_and_edge_validation(client: TestClient, tmp_path: Path):
    project = tmp_path / "dup-scan-app"
    project.mkdir()
    (project / "index.html").write_text("<h1>Hi</h1>", encoding="utf-8")

    first = client.post(
        "/api/workspaces/scan", json={"path": str(project), "create_workspace": True}
    )
    assert first.status_code == 200
    second = client.post(
        "/api/workspaces/scan", json={"path": str(project), "create_workspace": True}
    )
    assert second.status_code == 200
    assert first.json()["workspace"]["nodes"][0]["id"] != second.json()["workspace"]["nodes"][0]["id"]

    # Cross-workspace edge in create_workspace is rejected
    existing_node_id = first.json()["workspace"]["nodes"][0]["id"]
    bad_ws = client.post(
        "/api/workspaces",
        json={
            "name": "Cross Edge WS",
            "nodes": [{"id": "local-node-1", "name": "Local Node", "command": "python -V"}],
            "edges": [
                {"source_node_id": "local-node-1", "target_node_id": existing_node_id}
            ],
        },
    )
    assert bad_ws.status_code == 400
    assert bad_ws.json()["code"] == "INVALID_EDGE"

    # Self-loop edge in update_layout is rejected
    ws_id = first.json()["workspace"]["id"]
    self_loop = client.put(
        f"/api/workspaces/{ws_id}/layout",
        json={
            "nodes": [],
            "edges": [
                {"source_node_id": existing_node_id, "target_node_id": existing_node_id}
            ],
        },
    )
    assert self_loop.status_code == 400
    assert self_loop.json()["code"] == "SELF_LOOP_EDGE"


def test_process_manager_cmd_metachar_block_and_cleanup_on_delete(
    client: TestClient, tmp_path: Path
):
    from backend.process_manager import ProcessManagerError, resolve_command_for_windows

    if sys.platform.startswith("win"):
        bat_file = tmp_path / "helper.bat"
        bat_file.write_text("@echo ok\n", encoding="utf-8")
        with pytest.raises(ProcessManagerError) as exc_info:
            resolve_command_for_windows(f'"{bat_file}" arg1 & echo injected')
        assert exc_info.value.code == "UNSAFE_COMMAND"

    ws = client.post("/api/workspaces", json={"name": "Cleanup WS"}).json()
    node = client.post(
        f"/api/workspaces/{ws['id']}/nodes",
        json={"name": "Temp Node", "command": "python -c \"print('hi')\""},
    ).json()
    node_id = node["id"]

    pm = client.app.state.pm
    pm.get_log_buffer(node_id).append("stdout", "sample line")
    assert node_id in pm._logs

    del_resp = client.delete(f"/api/nodes/{node_id}")
    assert del_resp.status_code == 200
    assert node_id not in pm._logs
    assert node_id not in pm._processes
