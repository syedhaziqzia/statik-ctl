"""Pydantic schemas for Statik API requests and responses."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class NodeCreate(BaseModel):
    """Payload for creating a node inside a Statik workspace."""

    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=120)
    kind: str = Field(default="service", max_length=40)
    command: str = Field(default="")
    cwd: str = Field(default="")
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    env: dict[str, str] = Field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0
    auto_start: bool = True
    health_url: Optional[str] = Field(default=None, max_length=500)
    auto_restart: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)


class NodeUpdate(BaseModel):
    """Partial update payload for editing an existing Statik node."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    kind: Optional[str] = Field(default=None, max_length=40)
    command: Optional[str] = None
    cwd: Optional[str] = None
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    env: Optional[dict[str, str]] = None
    x: Optional[float] = None
    y: Optional[float] = None
    auto_start: Optional[bool] = None
    health_url: Optional[str] = Field(default=None, max_length=500)
    auto_restart: Optional[bool] = None
    meta: Optional[dict[str, Any]] = None


class NodeOut(BaseModel):
    """Serialized representation of a Statik workspace node."""

    id: str
    workspace_id: str
    name: str
    kind: str
    command: str
    cwd: str
    port: Optional[int] = None
    env: dict[str, str] = Field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0
    auto_start: bool = True
    health_url: Optional[str] = None
    auto_restart: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class EdgeCreate(BaseModel):
    """Payload for creating an edge between two nodes."""

    id: Optional[str] = None
    source_node_id: str = Field(..., min_length=1)
    target_node_id: str = Field(..., min_length=1)
    label: str = Field(default="", max_length=80)
    kind: str = Field(default="dependency", max_length=40)


class EdgeOut(BaseModel):
    """Serialized representation of a Statik edge."""

    id: str
    workspace_id: str
    source_node_id: str
    target_node_id: str
    label: str = ""
    kind: str = "dependency"


class WorkspaceCreate(BaseModel):
    """Payload for creating a new Statik workspace."""

    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=120)
    root_path: str = Field(default="")
    description: str = Field(default="", max_length=500)
    is_demo: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)
    nodes: list[NodeCreate] = Field(default_factory=list)
    edges: list[EdgeCreate] = Field(default_factory=list)


class WorkspaceUpdate(BaseModel):
    """Partial update payload for editing an existing Statik workspace."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    root_path: Optional[str] = None


class WorkspaceOut(BaseModel):
    """Serialized representation of a Statik workspace with its graph."""

    id: str
    name: str
    root_path: str
    description: str = ""
    is_demo: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)
    nodes: list[NodeOut] = Field(default_factory=list)
    edges: list[EdgeOut] = Field(default_factory=list)
    created_at: str
    updated_at: str


class NodePositionUpdate(BaseModel):
    """Single node coordinate update for the visual canvas."""

    id: str = Field(..., min_length=1)
    x: float
    y: float


class LayoutUpdateRequest(BaseModel):
    """Payload for persisting workspace node positions and optional edges."""

    nodes: list[NodePositionUpdate] = Field(default_factory=list)
    edges: Optional[list[EdgeCreate]] = None


class WorkspaceScanRequest(BaseModel):
    """Payload for scanning a local Windows/POSIX directory."""

    path: str = Field(..., min_length=1)
    name: Optional[str] = Field(default=None, max_length=120)
    create_workspace: bool = False


class DetectedGitInfo(BaseModel):
    """Git repository details discovered during a workspace scan."""

    present: bool = False
    branch: Optional[str] = None
    remote: Optional[str] = None


class DetectedEnvFile(BaseModel):
    """Metadata about a discovered .env file (keys only, never values)."""

    path: str
    keys: list[str] = Field(default_factory=list)


class DetectedSummary(BaseModel):
    """Summary of stacks and artifacts detected in a scanned directory."""

    stacks: list[str] = Field(default_factory=list)
    git: DetectedGitInfo = Field(default_factory=DetectedGitInfo)
    env_files: list[DetectedEnvFile] = Field(default_factory=list)
    scripts: list[str] = Field(default_factory=list)
    venv_detected: bool = False


class WorkspaceScanResponse(BaseModel):
    """Response returned by POST /api/workspaces/scan."""

    root_path: str
    suggested_name: str
    detected: DetectedSummary
    nodes: list[NodeCreate] = Field(default_factory=list)
    edges: list[EdgeCreate] = Field(default_factory=list)
    workspace: Optional[WorkspaceOut] = None


class NodeStatusOut(BaseModel):
    """Live runtime and port status for a single Statik node."""

    node_id: str
    workspace_id: Optional[str] = None
    name: Optional[str] = None
    state: Literal["stopped", "starting", "running", "crashed", "conflict"] = "stopped"
    running: bool = False
    pid: Optional[int] = None
    port: Optional[int] = None
    port_in_use: bool = False
    port_conflict: bool = False
    port_owner_pid: Optional[int] = None
    port_owner_name: Optional[str] = None
    exit_code: Optional[int] = None
    started_at: Optional[str] = None
    uptime_seconds: Optional[float] = None
    cpu_percent: Optional[float] = None
    memory_mb: Optional[float] = None
    command: Optional[str] = None
    cwd: Optional[str] = None
    last_error: Optional[str] = None
    already_running: bool = False
    health_url: Optional[str] = None
    health_status: Literal["none", "starting", "healthy", "unhealthy"] = "none"
    auto_restart: bool = False
    restart_count: int = 0


class NodeActionOutcome(BaseModel):
    """Per-node result within a workspace boot or shutdown operation."""

    node_id: str
    name: str
    ok: bool
    action: str
    status: Optional[NodeStatusOut] = None
    error: Optional[str] = None
    code: Optional[str] = None


class WorkspaceBatchActionResponse(BaseModel):
    """Response for POST /api/workspaces/{id}/boot and /shutdown."""

    workspace_id: str
    action: Literal["boot", "shutdown"]
    ok: bool
    succeeded: int
    failed: int
    skipped: int = 0
    results: list[NodeActionOutcome] = Field(default_factory=list)


class LogEntry(BaseModel):
    """Single stdout/stderr/system log line captured for a node."""

    seq: int
    timestamp: str
    stream: Literal["stdout", "stderr", "system"] = "stdout"
    line: str


class ErrorResponse(BaseModel):
    """Consistent JSON error envelope returned by Statik."""

    error: str
    code: str
    detail: Any = None
