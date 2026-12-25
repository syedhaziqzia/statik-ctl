"""Statik FastAPI application — local workspace & process switchboard."""

from __future__ import annotations

import logging
import os
import urllib.parse
import uuid
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.db import Database, DatabaseError, REPO_ROOT
from backend.detector import DetectorError, scan_workspace_path
from backend.process_manager import ProcessManager, ProcessManagerError
from backend.schemas import (
    EdgeCreate,
    EdgeOut,
    ErrorResponse,
    LayoutUpdateRequest,
    NodeActionOutcome,
    NodeCreate,
    NodeOut,
    NodeStatusOut,
    NodeUpdate,
    WorkspaceBatchActionResponse,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceScanRequest,
    WorkspaceScanResponse,
    WorkspaceUpdate,
)

DEFAULT_FRONTEND_DIR = REPO_ROOT / "frontend"
logger = logging.getLogger("statik")
_DEFAULT_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MUTATING_METHODS = frozenset({"POST", "PUT", "DELETE", "PATCH"})


def _parse_host_header(raw_host: str) -> str:
    """Extract normalized hostname (without port or IPv6 brackets) from a Host header."""
    host = raw_host.strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end != -1 else host
    if host.count(":") == 1:
        return host.split(":", 1)[0]
    return host


def _allowed_hosts_from_env() -> set[str]:
    env_val = os.environ.get("STATIK_ALLOWED_HOSTS", "").strip()
    hosts = set(_DEFAULT_ALLOWED_HOSTS)
    if env_val:
        for item in env_val.split(","):
            cleaned = _parse_host_header(item)
            if cleaned:
                hosts.add(cleaned)
    return hosts


def _remap_scanned_ids(
    nodes: list[NodeCreate],
    edges: list[EdgeCreate],
    db: Database,
) -> tuple[list[NodeCreate], list[EdgeCreate]]:
    """Remap scanned node/edge IDs when collisions exist so re-scanning a folder succeeds."""
    id_map: dict[str, str] = {}
    remapped_nodes: list[NodeCreate] = []
    for node in nodes:
        if node.id and db.get_node(node.id) is not None:
            new_id = f"{node.id}-{uuid.uuid4().hex[:6]}"
            id_map[node.id] = new_id
            remapped_nodes.append(node.model_copy(update={"id": new_id}))
        else:
            remapped_nodes.append(node)

    remapped_edges: list[EdgeCreate] = []
    for edge in edges:
        src = id_map.get(edge.source_node_id, edge.source_node_id)
        dst = id_map.get(edge.target_node_id, edge.target_node_id)
        edge_id = (
            f"edge-{src}-{dst}-{uuid.uuid4().hex[:6]}"
            if (edge.id and (src != edge.source_node_id or dst != edge.target_node_id))
            else edge.id
        )
        remapped_edges.append(
            edge.model_copy(
                update={"id": edge_id, "source_node_id": src, "target_node_id": dst}
            )
        )
    return remapped_nodes, remapped_edges


def _order_nodes_for_boot(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Order workspace nodes so dependencies start before dependents.

    Edge direction convention: source_node -> target_node means source depends on / calls target,
    so target should boot before source. Cycles fall back cleanly to original order.
    """
    node_map = {n["id"]: n for n in nodes}
    in_degree: dict[str, int] = {n["id"]: 0 for n in nodes}
    dependents: dict[str, list[str]] = {n["id"]: [] for n in nodes}

    for edge in edges:
        src = edge["source_node_id"]
        dst = edge["target_node_id"]
        if src in node_map and dst in node_map and src != dst:
            dependents[dst].append(src)
            in_degree[src] += 1

    queue = deque(n["id"] for n in nodes if in_degree[n["id"]] == 0)
    ordered_ids: list[str] = []
    visited: set[str] = set()

    while queue:
        nid = queue.popleft()
        if nid in visited:
            continue
        visited.add(nid)
        ordered_ids.append(nid)
        for dep in dependents[nid]:
            in_degree[dep] -= 1
            if in_degree[dep] == 0:
                queue.append(dep)

    for n in nodes:
        if n["id"] not in visited:
            ordered_ids.append(n["id"])

    return [node_map[nid] for nid in ordered_ids]


def create_app(
    db_path: str | Path | None = None,
    frontend_dir: str | Path | None = None,
    seed_demo: bool = True,
    allowed_hosts: set[str] | None = None,
) -> FastAPI:
    """Create and configure a Statik FastAPI application instance."""
    database = Database(db_path=db_path)
    database.init_db(seed_demo=seed_demo)
    process_manager = ProcessManager()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        yield
        application.state.pm.stop_all()

    application = FastAPI(
        title="Statik",
        description="Statik — Windows-first visual workspace & local process switchboard.",
        version="0.2.0",
        lifespan=lifespan,
    )
    application.state.db = database
    application.state.pm = process_manager
    permitted_hosts = (
        {_parse_host_header(h) for h in allowed_hosts if _parse_host_header(h)}
        if allowed_hosts is not None
        else _allowed_hosts_from_env()
    )

    @application.middleware("http")
    async def enforce_local_host_and_origin(request: Request, call_next):
        raw_host = request.headers.get("host", "")
        host = _parse_host_header(raw_host)
        if host and host not in permitted_hosts:
            return JSONResponse(
                status_code=403,
                content=ErrorResponse(
                    error=f"Disallowed Host header: '{raw_host}'.",
                    code="INVALID_HOST",
                ).model_dump(),
            )

        if request.method in _MUTATING_METHODS:
            origin = request.headers.get("origin")
            if origin:
                parsed = urllib.parse.urlparse(origin)
                origin_host = (parsed.hostname or "").lower()
                if origin_host not in permitted_hosts:
                    return JSONResponse(
                        status_code=403,
                        content=ErrorResponse(
                            error="Cross-origin state-changing request blocked.",
                            code="CSRF_BLOCKED",
                        ).model_dump(),
                    )
                if raw_host and parsed.netloc.lower() != raw_host.lower():
                    return JSONResponse(
                        status_code=403,
                        content=ErrorResponse(
                            error="Cross-origin state-changing request blocked.",
                            code="CSRF_BLOCKED",
                        ).model_dump(),
                    )

        return await call_next(request)

    # Strict loopback CORS (frontend is served same-origin; no arbitrary-port regex or credentials)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1",
            "http://localhost",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    # ---- Graceful JSON exception handlers ----

    @application.exception_handler(DetectorError)
    async def handle_detector_error(_request: Request, exc: DetectorError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(error=exc.message, code=exc.code).model_dump(),
        )

    @application.exception_handler(ProcessManagerError)
    async def handle_pm_error(_request: Request, exc: ProcessManagerError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(
                error=exc.message, code=exc.code, detail=exc.detail
            ).model_dump(),
        )

    @application.exception_handler(DatabaseError)
    async def handle_db_error(_request: Request, exc: DatabaseError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(error=exc.message, code=exc.code).model_dump(),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=ErrorResponse(
                error="Invalid request payload.",
                code="VALIDATION_ERROR",
                detail=exc.errors(),
            ).model_dump(),
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        detail = exc.detail
        message = detail if isinstance(detail, str) else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(
                error=message,
                code=f"HTTP_{exc.status_code}",
                detail=None if isinstance(detail, str) else detail,
            ).model_dump(),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception in Statik: %s", exc)
        return JSONResponse(
            status_code=500,
            content=ErrorResponse(
                error="An unexpected internal error occurred in Statik.",
                code="INTERNAL_ERROR",
            ).model_dump(),
        )

    # ---- Health & Workspace endpoints ----

    @application.get("/api/health")
    def health_check() -> dict[str, str]:
        return {"service": "Statik", "status": "ok"}

    @application.get("/api/workspaces", response_model=list[WorkspaceOut])
    def list_workspaces(request: Request) -> list[dict[str, Any]]:
        return request.app.state.db.list_workspaces()

    @application.get("/api/workspaces/{workspace_id}", response_model=WorkspaceOut)
    def get_workspace(workspace_id: str, request: Request) -> dict[str, Any]:
        ws = request.app.state.db.get_workspace(workspace_id)
        if not ws:
            raise HTTPException(
                status_code=404, detail=f"Workspace '{workspace_id}' not found."
            )
        return ws

    @application.post("/api/workspaces", response_model=WorkspaceOut, status_code=201)
    def create_workspace(payload: WorkspaceCreate, request: Request) -> dict[str, Any]:
        return request.app.state.db.create_workspace(payload)

    @application.put("/api/workspaces/{workspace_id}", response_model=WorkspaceOut)
    def update_workspace(
        workspace_id: str, payload: WorkspaceUpdate, request: Request
    ) -> dict[str, Any]:
        updated = request.app.state.db.update_workspace(workspace_id, payload)
        if not updated:
            raise HTTPException(
                status_code=404, detail=f"Workspace '{workspace_id}' not found."
            )
        return updated

    @application.delete("/api/workspaces/{workspace_id}")
    def delete_workspace(workspace_id: str, request: Request) -> dict[str, Any]:
        ws = request.app.state.db.get_workspace(workspace_id)
        if not ws:
            raise HTTPException(
                status_code=404, detail=f"Workspace '{workspace_id}' not found."
            )
        for node in ws["nodes"]:
            request.app.state.pm.stop_node(node)
            request.app.state.pm.remove_node(node["id"])
        request.app.state.db.delete_workspace(workspace_id)
        return {"deleted": True, "workspace_id": workspace_id}

    @application.post("/api/workspaces/scan", response_model=WorkspaceScanResponse)
    def scan_workspace(
        payload: WorkspaceScanRequest, request: Request
    ) -> WorkspaceScanResponse:
        result = scan_workspace_path(payload.path, name_override=payload.name)
        if payload.create_workspace:
            nodes, edges = _remap_scanned_ids(
                result.nodes, result.edges, request.app.state.db
            )
            created = request.app.state.db.create_workspace(
                WorkspaceCreate(
                    name=result.suggested_name,
                    root_path=result.root_path,
                    description=f"Scanned by Statik ({', '.join(result.detected.stacks) or 'custom'}).",
                    meta=result.detected.model_dump(),
                    nodes=nodes,
                    edges=edges,
                )
            )
            result.workspace = WorkspaceOut(**created)
        return result

    @application.put("/api/workspaces/{workspace_id}/layout", response_model=WorkspaceOut)
    def update_workspace_layout(
        workspace_id: str, payload: LayoutUpdateRequest, request: Request
    ) -> dict[str, Any]:
        updated = request.app.state.db.update_layout(workspace_id, payload)
        if not updated:
            raise HTTPException(
                status_code=404, detail=f"Workspace '{workspace_id}' not found."
            )
        return updated

    @application.post(
        "/api/workspaces/{workspace_id}/nodes", response_model=NodeOut, status_code=201
    )
    def add_node_to_workspace(
        workspace_id: str, payload: NodeCreate, request: Request
    ) -> dict[str, Any]:
        return request.app.state.db.create_node(workspace_id, payload)

    @application.put("/api/nodes/{node_id}", response_model=NodeOut)
    def update_node(
        node_id: str, payload: NodeUpdate, request: Request
    ) -> dict[str, Any]:
        updated = request.app.state.db.update_node(node_id, payload)
        if not updated:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
        request.app.state.pm.sync_node_config(updated)
        return updated

    @application.delete("/api/nodes/{node_id}")
    def delete_node(node_id: str, request: Request) -> dict[str, Any]:
        node = request.app.state.db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
        request.app.state.pm.stop_node(node)
        request.app.state.pm.remove_node(node_id)
        request.app.state.db.delete_node(node_id)
        return {"deleted": True, "node_id": node_id}

    @application.post(
        "/api/workspaces/{workspace_id}/edges", response_model=EdgeOut, status_code=201
    )
    def add_edge_to_workspace(
        workspace_id: str, payload: EdgeCreate, request: Request
    ) -> dict[str, Any]:
        return request.app.state.db.create_edge(workspace_id, payload)

    @application.delete("/api/edges/{edge_id}")
    def delete_edge(edge_id: str, request: Request) -> dict[str, Any]:
        deleted = request.app.state.db.delete_edge(edge_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Edge '{edge_id}' not found.")
        return {"deleted": True, "edge_id": edge_id}

    # ---- Process control & telemetry endpoints ----

    @application.post("/api/nodes/{node_id}/start", response_model=NodeStatusOut)
    def start_node(node_id: str, request: Request) -> NodeStatusOut:
        node = request.app.state.db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
        ws = request.app.state.db.get_workspace(node["workspace_id"])
        ws_root = ws["root_path"] if ws else ""
        return request.app.state.pm.start_node(node, workspace_root=ws_root)

    @application.post("/api/nodes/{node_id}/stop", response_model=NodeStatusOut)
    def stop_node(node_id: str, request: Request) -> NodeStatusOut:
        node = request.app.state.db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
        return request.app.state.pm.stop_node(node)

    @application.get("/api/nodes/{node_id}/status", response_model=NodeStatusOut)
    def node_status(node_id: str, request: Request) -> NodeStatusOut:
        node = request.app.state.db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
        return request.app.state.pm.get_status(node)

    @application.get("/api/nodes/{node_id}/logs")
    async def node_logs(
        node_id: str,
        request: Request,
        tail: int = Query(default=100, ge=0, le=500),
        follow: bool = Query(default=True),
        max_events: Optional[int] = Query(default=None, ge=1, le=5000),
    ) -> StreamingResponse:
        node = request.app.state.db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")

        stream = request.app.state.pm.stream_logs_sse(
            node_id=node_id,
            tail=tail,
            follow=follow,
            max_events=max_events,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @application.post(
        "/api/workspaces/{workspace_id}/boot",
        response_model=WorkspaceBatchActionResponse,
    )
    def boot_workspace(
        workspace_id: str, request: Request
    ) -> WorkspaceBatchActionResponse:
        ws = request.app.state.db.get_workspace(workspace_id)
        if not ws:
            raise HTTPException(
                status_code=404, detail=f"Workspace '{workspace_id}' not found."
            )

        ordered = _order_nodes_for_boot(ws["nodes"], ws["edges"])
        outcomes: list[NodeActionOutcome] = []
        succeeded = 0
        failed = 0
        skipped = 0

        for node in ordered:
            if not node.get("auto_start", True):
                skipped += 1
                outcomes.append(
                    NodeActionOutcome(
                        node_id=node["id"],
                        name=node["name"],
                        ok=True,
                        action="skipped",
                        status=request.app.state.pm.get_status(node),
                    )
                )
                continue
            try:
                status = request.app.state.pm.start_node(node, workspace_root=ws["root_path"])
                succeeded += 1
                outcomes.append(
                    NodeActionOutcome(
                        node_id=node["id"],
                        name=node["name"],
                        ok=True,
                        action="started",
                        status=status,
                    )
                )
            except ProcessManagerError as exc:
                failed += 1
                outcomes.append(
                    NodeActionOutcome(
                        node_id=node["id"],
                        name=node["name"],
                        ok=False,
                        action="failed",
                        status=request.app.state.pm.get_status(node),
                        error=exc.message,
                        code=exc.code,
                    )
                )

        return WorkspaceBatchActionResponse(
            workspace_id=workspace_id,
            action="boot",
            ok=(failed == 0),
            succeeded=succeeded,
            failed=failed,
            skipped=skipped,
            results=outcomes,
        )

    @application.post(
        "/api/workspaces/{workspace_id}/shutdown",
        response_model=WorkspaceBatchActionResponse,
    )
    def shutdown_workspace(
        workspace_id: str, request: Request
    ) -> WorkspaceBatchActionResponse:
        ws = request.app.state.db.get_workspace(workspace_id)
        if not ws:
            raise HTTPException(
                status_code=404, detail=f"Workspace '{workspace_id}' not found."
            )

        # Shut down in reverse boot order (dependents before dependencies)
        ordered = list(reversed(_order_nodes_for_boot(ws["nodes"], ws["edges"])))
        outcomes: list[NodeActionOutcome] = []
        succeeded = 0
        failed = 0

        for node in ordered:
            try:
                status = request.app.state.pm.stop_node(node)
                succeeded += 1
                outcomes.append(
                    NodeActionOutcome(
                        node_id=node["id"],
                        name=node["name"],
                        ok=True,
                        action="stopped",
                        status=status,
                    )
                )
            except ProcessManagerError as exc:
                failed += 1
                outcomes.append(
                    NodeActionOutcome(
                        node_id=node["id"],
                        name=node["name"],
                        ok=False,
                        action="failed",
                        error=exc.message,
                        code=exc.code,
                    )
                )

        return WorkspaceBatchActionResponse(
            workspace_id=workspace_id,
            action="shutdown",
            ok=(failed == 0),
            succeeded=succeeded,
            failed=failed,
            skipped=0,
            results=outcomes,
        )

    # Mount static frontend if present (Pass 2)
    static_dir = Path(frontend_dir) if frontend_dir is not None else DEFAULT_FRONTEND_DIR
    if static_dir.is_dir():
        application.mount(
            "/",
            StaticFiles(directory=str(static_dir), html=True),
            name="statik-frontend",
        )

    return application


app = create_app()
