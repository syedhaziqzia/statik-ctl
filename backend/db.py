"""SQLite persistence layer for Statik workspaces, nodes, and edges."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.schemas import (
    EdgeCreate,
    LayoutUpdateRequest,
    NodeCreate,
    NodeUpdate,
    WorkspaceCreate,
    WorkspaceUpdate,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = Path(os.environ.get("STATIK_DB_PATH", str(REPO_ROOT / "statik.db")))


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str = "") -> str:
    token = uuid.uuid4().hex[:12]
    return f"{prefix}-{token}" if prefix else token


DEMO_API_COMMAND = (
    "python -u -c \""
    "import http.server, json; "
    "H = type('H', (http.server.BaseHTTPRequestHandler,), {"
    "'do_GET': lambda s: ("
    "s.send_response(200), "
    "s.send_header('Content-Type', 'application/json'), "
    "s.end_headers(), "
    "s.wfile.write(json.dumps({'service': 'Statik Demo API', 'status': 'ok', 'path': s.path}).encode())"
    "), "
    "'log_message': lambda s, f, *a: print('[Statik Demo API]', f % a, flush=True)"
    "}); "
    "print('[Statik Demo API] Listening on http://127.0.0.1:18101', flush=True); "
    "http.server.ThreadingHTTPServer(('127.0.0.1', 18101), H).serve_forever()\""
)

DEMO_FRONTEND_COMMAND = (
    "python -u -c \""
    "import http.server; "
    "HTML = b'<!doctype html><html><head><title>Statik Demo</title></head>"
    "<body><h1>Statik Demo Frontend</h1><p>Served by Statik Demo Workspace.</p></body></html>'; "
    "H = type('H', (http.server.BaseHTTPRequestHandler,), {"
    "'do_GET': lambda s: ("
    "s.send_response(200), "
    "s.send_header('Content-Type', 'text/html; charset=utf-8'), "
    "s.end_headers(), "
    "s.wfile.write(HTML)"
    "), "
    "'log_message': lambda s, f, *a: print('[Statik Demo Frontend]', f % a, flush=True)"
    "}); "
    "print('[Statik Demo Frontend] Serving on http://127.0.0.1:18102', flush=True); "
    "http.server.ThreadingHTTPServer(('127.0.0.1', 18102), H).serve_forever()\""
)

DEMO_ECHO_COMMAND = (
    "python -u -c \""
    "import itertools, time; "
    "print('[Statik Demo Worker] Echo worker online', flush=True); "
    "[print('[Statik Demo Worker] Heartbeat #' + str(i), flush=True) or time.sleep(2) "
    "for i in itertools.count(1)]\""
)


class DatabaseError(Exception):
    """Raised when a Statik SQLite operation fails with a client-actionable reason."""

    def __init__(self, message: str, code: str = "DB_ERROR", status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class Database:
    """Thread-safe stdlib sqlite3 store for Statik."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self, seed_demo: bool = True) -> None:
        """Create Statik tables if missing and optionally seed the Demo Workspace."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    root_path TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nodes (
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
                    health_url TEXT,
                    auto_restart INTEGER NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS edges (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    source_node_id TEXT NOT NULL,
                    target_node_id TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'dependency',
                    FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
                    FOREIGN KEY (source_node_id) REFERENCES nodes(id) ON DELETE CASCADE,
                    FOREIGN KEY (target_node_id) REFERENCES nodes(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_nodes_workspace ON nodes(workspace_id);
                CREATE INDEX IF NOT EXISTS idx_edges_workspace ON edges(workspace_id);
                """
            )
            self._migrate_schema_in_conn(conn)
            if seed_demo:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM workspaces").fetchone()
                if row and row["cnt"] == 0:
                    self._seed_demo_in_conn(conn)

    @staticmethod
    def _migrate_schema_in_conn(conn: sqlite3.Connection) -> None:
        """Apply safe, non-destructive column migrations on existing Statik databases."""
        existing_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(nodes)").fetchall()
        }
        if "health_url" not in existing_cols:
            conn.execute("ALTER TABLE nodes ADD COLUMN health_url TEXT")
            conn.execute(
                """
                UPDATE nodes
                SET health_url = '/health'
                WHERE id = 'demo-api' AND workspace_id = 'demo-workspace' AND health_url IS NULL
                """
            )
        if "auto_restart" not in existing_cols:
            conn.execute(
                "ALTER TABLE nodes ADD COLUMN auto_restart INTEGER NOT NULL DEFAULT 0"
            )

    def _seed_demo_in_conn(self, conn: sqlite3.Connection) -> None:
        now = utc_now_iso()
        ws_id = "demo-workspace"
        demo_root = str(REPO_ROOT)

        conn.execute(
            """
            INSERT INTO workspaces (id, name, root_path, description, is_demo, meta_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ws_id,
                "Demo Workspace",
                demo_root,
                "Built-in Statik sandbox with safe local Python API, static frontend, and echo worker nodes.",
                1,
                json.dumps({"built_in": True, "brand": "Statik"}),
                now,
                now,
            ),
        )

        demo_nodes = [
            (
                "demo-api",
                ws_id,
                "Demo Python API",
                "fastapi",
                DEMO_API_COMMAND,
                demo_root,
                18101,
                json.dumps({"STATIK_DEMO": "1"}),
                80.0,
                185.0,
                1,
                "/health",
                0,
                json.dumps({"url": "http://127.0.0.1:18101", "role": "backend"}),
                now,
                now,
            ),
            (
                "demo-frontend",
                ws_id,
                "Demo Static Frontend",
                "static",
                DEMO_FRONTEND_COMMAND,
                demo_root,
                18102,
                json.dumps({"STATIK_DEMO": "1"}),
                520.0,
                50.0,
                1,
                None,
                0,
                json.dumps({"url": "http://127.0.0.1:18102", "role": "frontend"}),
                now,
                now,
            ),
            (
                "demo-echo",
                ws_id,
                "Demo Echo Worker",
                "script",
                DEMO_ECHO_COMMAND,
                demo_root,
                None,
                json.dumps({"STATIK_DEMO": "1"}),
                520.0,
                320.0,
                1,
                None,
                0,
                json.dumps({"role": "worker"}),
                now,
                now,
            ),
        ]

        conn.executemany(
            """
            INSERT INTO nodes (
                id, workspace_id, name, kind, command, cwd, port,
                env_json, x, y, auto_start, health_url, auto_restart,
                meta_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            demo_nodes,
        )

        demo_edges = [
            ("demo-edge-fe-api", ws_id, "demo-frontend", "demo-api", "calls API", "http"),
            ("demo-edge-worker-api", ws_id, "demo-echo", "demo-api", "monitors", "dependency"),
        ]
        conn.executemany(
            """
            INSERT INTO edges (id, workspace_id, source_node_id, target_node_id, label, kind)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            demo_edges,
        )

    @staticmethod
    def _normalize_health_url(raw: Optional[str]) -> Optional[str]:
        if raw is None:
            return None
        cleaned = raw.strip()
        return cleaned if cleaned else None

    @staticmethod
    def _row_to_node(row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        return {
            "id": row["id"],
            "workspace_id": row["workspace_id"],
            "name": row["name"],
            "kind": row["kind"],
            "command": row["command"],
            "cwd": row["cwd"],
            "port": row["port"],
            "env": json.loads(row["env_json"] or "{}"),
            "x": float(row["x"]),
            "y": float(row["y"]),
            "auto_start": bool(row["auto_start"]),
            "health_url": row["health_url"] if "health_url" in keys else None,
            "auto_restart": bool(row["auto_restart"]) if "auto_restart" in keys else False,
            "meta": json.loads(row["meta_json"] or "{}"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _row_to_edge(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "workspace_id": row["workspace_id"],
            "source_node_id": row["source_node_id"],
            "target_node_id": row["target_node_id"],
            "label": row["label"],
            "kind": row["kind"],
        }

    def _hydrate_workspace(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        ws_id = row["id"]
        node_rows = conn.execute(
            "SELECT * FROM nodes WHERE workspace_id = ? ORDER BY created_at ASC, name ASC",
            (ws_id,),
        ).fetchall()
        edge_rows = conn.execute(
            "SELECT * FROM edges WHERE workspace_id = ? ORDER BY id ASC",
            (ws_id,),
        ).fetchall()
        return {
            "id": ws_id,
            "name": row["name"],
            "root_path": row["root_path"],
            "description": row["description"],
            "is_demo": bool(row["is_demo"]),
            "meta": json.loads(row["meta_json"] or "{}"),
            "nodes": [self._row_to_node(r) for r in node_rows],
            "edges": [self._row_to_edge(r) for r in edge_rows],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_workspaces(self) -> list[dict[str, Any]]:
        """Return all Statik workspaces with their nodes and edges."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM workspaces ORDER BY is_demo DESC, created_at ASC"
            ).fetchall()
            return [self._hydrate_workspace(conn, r) for r in rows]

    def get_workspace(self, workspace_id: str) -> Optional[dict[str, Any]]:
        """Return a single workspace by ID, or None if not found."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workspaces WHERE id = ?",
                (workspace_id,),
            ).fetchone()
            if not row:
                return None
            return self._hydrate_workspace(conn, row)

    def create_workspace(self, payload: WorkspaceCreate) -> dict[str, Any]:
        """Create a workspace along with any initial nodes and edges."""
        now = utc_now_iso()
        ws_id = payload.id or _new_id("ws")
        node_id_map: dict[str, str] = {}

        with self._connect() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO workspaces (
                        id, name, root_path, description, is_demo, meta_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ws_id,
                        payload.name.strip(),
                        payload.root_path.strip(),
                        payload.description.strip(),
                        1 if payload.is_demo else 0,
                        json.dumps(payload.meta),
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise DatabaseError(
                    f"Workspace with id '{ws_id}' already exists.",
                    code="WORKSPACE_EXISTS",
                    status_code=409,
                ) from exc

            created_node_ids: set[str] = set()
            for node in payload.nodes:
                requested_id = node.id
                final_id = requested_id or _new_id("node")
                if requested_id:
                    node_id_map[requested_id] = final_id
                created_node_ids.add(final_id)
                cwd = node.cwd.strip() or payload.root_path.strip()
                try:
                    conn.execute(
                        """
                        INSERT INTO nodes (
                            id, workspace_id, name, kind, command, cwd, port,
                            env_json, x, y, auto_start, health_url, auto_restart,
                            meta_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            final_id,
                            ws_id,
                            node.name.strip(),
                            node.kind.strip() or "service",
                            node.command,
                            cwd,
                            node.port,
                            json.dumps(node.env),
                            float(node.x),
                            float(node.y),
                            1 if node.auto_start else 0,
                            self._normalize_health_url(node.health_url),
                            1 if node.auto_restart else 0,
                            json.dumps(node.meta),
                            now,
                            now,
                        ),
                    )
                except sqlite3.IntegrityError as exc:
                    raise DatabaseError(
                        f"Node with id '{final_id}' already exists.",
                        code="NODE_EXISTS",
                        status_code=409,
                    ) from exc

            for edge in payload.edges:
                edge_id = edge.id or _new_id("edge")
                src = node_id_map.get(edge.source_node_id, edge.source_node_id)
                dst = node_id_map.get(edge.target_node_id, edge.target_node_id)
                if src == dst:
                    raise DatabaseError(
                        "Self-loop edges are not allowed.",
                        code="SELF_LOOP_EDGE",
                        status_code=400,
                    )
                if src not in created_node_ids or dst not in created_node_ids:
                    raise DatabaseError(
                        f"Invalid edge '{src}' -> '{dst}': referenced node does not belong to workspace '{ws_id}'.",
                        code="INVALID_EDGE",
                        status_code=400,
                    )
                try:
                    conn.execute(
                        """
                        INSERT INTO edges (id, workspace_id, source_node_id, target_node_id, label, kind)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (edge_id, ws_id, src, dst, edge.label, edge.kind),
                    )
                except sqlite3.IntegrityError as exc:
                    raise DatabaseError(
                        f"Edge with id '{edge_id}' already exists.",
                        code="EDGE_EXISTS",
                        status_code=409,
                    ) from exc

            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
            return self._hydrate_workspace(conn, row)

    def update_workspace(
        self, workspace_id: str, payload: WorkspaceUpdate
    ) -> Optional[dict[str, Any]]:
        """Validate and persist partial updates to an existing workspace."""
        now = utc_now_iso()
        fields = payload.model_fields_set

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()
            if not existing:
                return None

            assignments: list[str] = []
            values: list[Any] = []

            if "name" in fields:
                if payload.name is None or not payload.name.strip():
                    raise DatabaseError(
                        "Workspace name cannot be empty.",
                        code="INVALID_WORKSPACE",
                        status_code=400,
                    )
                assignments.append("name = ?")
                values.append(payload.name.strip())

            if "description" in fields:
                assignments.append("description = ?")
                values.append(
                    "" if payload.description is None else payload.description.strip()
                )

            if "root_path" in fields:
                assignments.append("root_path = ?")
                values.append(
                    "" if payload.root_path is None else payload.root_path.strip()
                )

            if assignments:
                assignments.append("updated_at = ?")
                values.append(now)
                values.append(workspace_id)
                conn.execute(
                    f"UPDATE workspaces SET {', '.join(assignments)} WHERE id = ?",
                    values,
                )

            row = conn.execute(
                "SELECT * FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()
            return self._hydrate_workspace(conn, row)

    def delete_workspace(self, workspace_id: str) -> bool:
        """Delete a workspace and cascade-delete its nodes and edges."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))
            return cur.rowcount > 0

    def get_node(self, node_id: str) -> Optional[dict[str, Any]]:
        """Fetch a single node by ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
            return self._row_to_node(row) if row else None

    def create_node(self, workspace_id: str, node: NodeCreate) -> dict[str, Any]:
        """Insert a node into an existing workspace."""
        now = utc_now_iso()
        node_id = node.id or _new_id("node")
        with self._connect() as conn:
            ws = conn.execute(
                "SELECT id, root_path FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()
            if not ws:
                raise DatabaseError(
                    f"Workspace '{workspace_id}' not found.",
                    code="WORKSPACE_NOT_FOUND",
                    status_code=404,
                )
            cwd = node.cwd.strip() or ws["root_path"]
            try:
                conn.execute(
                    """
                    INSERT INTO nodes (
                        id, workspace_id, name, kind, command, cwd, port,
                        env_json, x, y, auto_start, health_url, auto_restart,
                        meta_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        node_id,
                        workspace_id,
                        node.name.strip(),
                        node.kind.strip() or "service",
                        node.command,
                        cwd,
                        node.port,
                        json.dumps(node.env),
                        float(node.x),
                        float(node.y),
                        1 if node.auto_start else 0,
                        self._normalize_health_url(node.health_url),
                        1 if node.auto_restart else 0,
                        json.dumps(node.meta),
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise DatabaseError(
                    f"Node with id '{node_id}' already exists.",
                    code="NODE_EXISTS",
                    status_code=409,
                ) from exc

            conn.execute(
                "UPDATE workspaces SET updated_at = ? WHERE id = ?", (now, workspace_id)
            )
            row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
            return self._row_to_node(row)

    def update_node(self, node_id: str, payload: NodeUpdate) -> Optional[dict[str, Any]]:
        """Validate and persist partial updates to an existing node."""
        now = utc_now_iso()
        fields = payload.model_fields_set

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM nodes WHERE id = ?", (node_id,)
            ).fetchone()
            if not existing:
                return None

            assignments: list[str] = []
            values: list[Any] = []

            if "name" in fields:
                if payload.name is None or not payload.name.strip():
                    raise DatabaseError(
                        "Node name cannot be empty.",
                        code="INVALID_NODE",
                        status_code=400,
                    )
                assignments.append("name = ?")
                values.append(payload.name.strip())

            if "kind" in fields:
                if payload.kind is None:
                    raise DatabaseError(
                        "Node kind cannot be null.",
                        code="INVALID_NODE",
                        status_code=400,
                    )
                assignments.append("kind = ?")
                values.append(payload.kind.strip() or "service")

            if "command" in fields:
                assignments.append("command = ?")
                values.append("" if payload.command is None else payload.command)

            if "cwd" in fields:
                assignments.append("cwd = ?")
                values.append("" if payload.cwd is None else payload.cwd.strip())

            if "port" in fields:
                assignments.append("port = ?")
                values.append(payload.port)

            if "env" in fields:
                assignments.append("env_json = ?")
                values.append(json.dumps(payload.env or {}))

            if "x" in fields:
                if payload.x is None:
                    raise DatabaseError(
                        "Node x coordinate cannot be null.",
                        code="INVALID_NODE",
                        status_code=400,
                    )
                assignments.append("x = ?")
                values.append(float(payload.x))

            if "y" in fields:
                if payload.y is None:
                    raise DatabaseError(
                        "Node y coordinate cannot be null.",
                        code="INVALID_NODE",
                        status_code=400,
                    )
                assignments.append("y = ?")
                values.append(float(payload.y))

            if "auto_start" in fields:
                if payload.auto_start is None:
                    raise DatabaseError(
                        "Node auto_start cannot be null.",
                        code="INVALID_NODE",
                        status_code=400,
                    )
                assignments.append("auto_start = ?")
                values.append(1 if payload.auto_start else 0)

            if "health_url" in fields:
                assignments.append("health_url = ?")
                values.append(self._normalize_health_url(payload.health_url))

            if "auto_restart" in fields:
                if payload.auto_restart is None:
                    raise DatabaseError(
                        "Node auto_restart cannot be null.",
                        code="INVALID_NODE",
                        status_code=400,
                    )
                assignments.append("auto_restart = ?")
                values.append(1 if payload.auto_restart else 0)

            if "meta" in fields:
                assignments.append("meta_json = ?")
                values.append(json.dumps(payload.meta or {}))

            if assignments:
                assignments.append("updated_at = ?")
                values.append(now)
                values.append(node_id)
                conn.execute(
                    f"UPDATE nodes SET {', '.join(assignments)} WHERE id = ?",
                    values,
                )
                conn.execute(
                    "UPDATE workspaces SET updated_at = ? WHERE id = ?",
                    (now, existing["workspace_id"]),
                )

            row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
            return self._row_to_node(row)

    def delete_node(self, node_id: str) -> bool:
        """Delete a single node by ID."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
            return cur.rowcount > 0

    def create_edge(self, workspace_id: str, edge: EdgeCreate) -> dict[str, Any]:
        """Insert a validated edge between two distinct nodes in the same workspace."""
        now = utc_now_iso()
        if edge.source_node_id == edge.target_node_id:
            raise DatabaseError(
                "Self-loop edges are not allowed.",
                code="SELF_LOOP_EDGE",
                status_code=400,
            )

        edge_id = edge.id or _new_id("edge")
        with self._connect() as conn:
            ws = conn.execute(
                "SELECT id FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()
            if not ws:
                raise DatabaseError(
                    f"Workspace '{workspace_id}' not found.",
                    code="WORKSPACE_NOT_FOUND",
                    status_code=404,
                )

            matching = {
                r["id"]
                for r in conn.execute(
                    """
                    SELECT id FROM nodes
                    WHERE workspace_id = ? AND id IN (?, ?)
                    """,
                    (workspace_id, edge.source_node_id, edge.target_node_id),
                ).fetchall()
            }
            if (
                edge.source_node_id not in matching
                or edge.target_node_id not in matching
            ):
                raise DatabaseError(
                    f"Edge '{edge.source_node_id}' -> '{edge.target_node_id}' references a node outside workspace '{workspace_id}'.",
                    code="INVALID_EDGE",
                    status_code=400,
                )

            try:
                conn.execute(
                    """
                    INSERT INTO edges (id, workspace_id, source_node_id, target_node_id, label, kind)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        edge_id,
                        workspace_id,
                        edge.source_node_id,
                        edge.target_node_id,
                        edge.label,
                        edge.kind,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise DatabaseError(
                    f"Edge with id '{edge_id}' already exists.",
                    code="EDGE_EXISTS",
                    status_code=409,
                ) from exc

            conn.execute(
                "UPDATE workspaces SET updated_at = ? WHERE id = ?",
                (now, workspace_id),
            )
            row = conn.execute("SELECT * FROM edges WHERE id = ?", (edge_id,)).fetchone()
            return self._row_to_edge(row)

    def delete_edge(self, edge_id: str) -> bool:
        """Delete a single edge by ID."""
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT workspace_id FROM edges WHERE id = ?", (edge_id,)
            ).fetchone()
            if not existing:
                return False
            cur = conn.execute("DELETE FROM edges WHERE id = ?", (edge_id,))
            if cur.rowcount > 0:
                conn.execute(
                    "UPDATE workspaces SET updated_at = ? WHERE id = ?",
                    (now, existing["workspace_id"]),
                )
                return True
            return False

    def update_layout(
        self, workspace_id: str, layout: LayoutUpdateRequest
    ) -> Optional[dict[str, Any]]:
        """Update node canvas coordinates and optionally replace workspace edges."""
        now = utc_now_iso()
        with self._connect() as conn:
            ws = conn.execute(
                "SELECT * FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()
            if not ws:
                return None

            existing_nodes = {
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM nodes WHERE workspace_id = ?", (workspace_id,)
                ).fetchall()
            }

            for item in layout.nodes:
                if item.id not in existing_nodes:
                    raise DatabaseError(
                        f"Node '{item.id}' does not belong to workspace '{workspace_id}'.",
                        code="NODE_NOT_IN_WORKSPACE",
                        status_code=400,
                    )
                conn.execute(
                    "UPDATE nodes SET x = ?, y = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                    (float(item.x), float(item.y), now, item.id, workspace_id),
                )

            if layout.edges is not None:
                conn.execute("DELETE FROM edges WHERE workspace_id = ?", (workspace_id,))
                for edge in layout.edges:
                    if edge.source_node_id == edge.target_node_id:
                        raise DatabaseError(
                            "Self-loop edges are not allowed.",
                            code="SELF_LOOP_EDGE",
                            status_code=400,
                        )
                    if edge.source_node_id not in existing_nodes or edge.target_node_id not in existing_nodes:
                        raise DatabaseError(
                            f"Edge '{edge.source_node_id}' -> '{edge.target_node_id}' references a node outside workspace '{workspace_id}'.",
                            code="INVALID_EDGE",
                            status_code=400,
                        )
                    edge_id = edge.id or _new_id("edge")
                    try:
                        conn.execute(
                            """
                            INSERT INTO edges (id, workspace_id, source_node_id, target_node_id, label, kind)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                edge_id,
                                workspace_id,
                                edge.source_node_id,
                                edge.target_node_id,
                                edge.label,
                                edge.kind,
                            ),
                        )
                    except sqlite3.IntegrityError as exc:
                        raise DatabaseError(
                            f"Edge with id '{edge_id}' already exists.",
                            code="EDGE_EXISTS",
                            status_code=409,
                        ) from exc

            conn.execute(
                "UPDATE workspaces SET updated_at = ? WHERE id = ?", (now, workspace_id)
            )
            row = conn.execute(
                "SELECT * FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()
            return self._hydrate_workspace(conn, row)
