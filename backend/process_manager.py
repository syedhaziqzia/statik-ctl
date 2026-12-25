"""Local process orchestration, port conflict checks, and SSE log streaming for Statik."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import psutil

from backend.schemas import LogEntry, NodeStatusOut


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProcessManagerError(Exception):
    """Structured error raised by Statik ProcessManager."""

    def __init__(
        self,
        message: str,
        code: str = "PROCESS_ERROR",
        status_code: int = 400,
        detail: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.detail = detail


class PortConflictError(ProcessManagerError):
    """Raised when a node's configured port is already held by another process."""

    def __init__(
        self,
        port: int,
        owner_pid: Optional[int] = None,
        owner_name: Optional[str] = None,
    ) -> None:
        owner_desc = ""
        if owner_pid is not None:
            owner_desc = f" (held by PID {owner_pid}" + (
                f", {owner_name})" if owner_name else ")"
            )
        super().__init__(
            message=f"Port {port} is already in use{owner_desc}.",
            code="PORT_CONFLICT",
            status_code=409,
            detail={
                "port": port,
                "owner_pid": owner_pid,
                "owner_name": owner_name,
            },
        )


@dataclass
class PortProbeResult:
    in_use: bool
    owner_pid: Optional[int] = None
    owner_name: Optional[str] = None


class NodeLogBuffer:
    """Thread-safe stdout/stderr ring buffer with async SSE subscriber fan-out."""

    def __init__(self, maxlen: int = 500) -> None:
        self._entries: deque[LogEntry] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._seq = 0
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[LogEntry]]] = []

    def append(self, stream: str, line: str) -> LogEntry:
        clean_stream = stream if stream in ("stdout", "stderr", "system") else "stdout"
        with self._lock:
            self._seq += 1
            entry = LogEntry(
                seq=self._seq,
                timestamp=_utc_now_iso(),
                stream=clean_stream,  # type: ignore[arg-type]
                line=line,
            )
            self._entries.append(entry)
            subscribers = list(self._subscribers)

        for loop, queue in subscribers:
            if not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(self._safe_put, queue, entry)
                except RuntimeError:
                    pass
        return entry

    @staticmethod
    def _safe_put(queue: asyncio.Queue[LogEntry], entry: LogEntry) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(entry)
        except asyncio.QueueFull:
            pass

    def tail(self, limit: int = 100) -> list[LogEntry]:
        with self._lock:
            if limit <= 0:
                return []
            return list(self._entries)[-limit:]

    def subscribe(
        self, loop: asyncio.AbstractEventLoop
    ) -> asyncio.Queue[LogEntry]:
        queue: asyncio.Queue[LogEntry] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append((loop, queue))
        return queue

    def unsubscribe(self, queue: asyncio.Queue[LogEntry]) -> None:
        with self._lock:
            self._subscribers = [
                (lp, q) for (lp, q) in self._subscribers if q is not queue
            ]


HEALTH_STARTUP_GRACE_SECONDS = 10.0
HEALTH_CHECK_TIMEOUT_SECONDS = 0.4
HEALTH_CACHE_OK_TTL_SECONDS = 1.0
HEALTH_CACHE_FAIL_TTL_SECONDS = 0.2
AUTO_RESTART_DELAY_SECONDS = 1.0
AUTO_RESTART_WINDOW_SECONDS = 60.0
AUTO_RESTART_MAX_ATTEMPTS = 5
_ALLOWED_HEALTH_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def resolve_local_health_url(
    health_url: Optional[str], port: Optional[int]
) -> Optional[str]:
    """Resolve and validate a localhost-only HTTP(S) health check URL."""
    if not health_url:
        return None
    raw = health_url.strip()
    if not raw:
        return None

    if raw.startswith("/"):
        if port is None:
            return None
        candidate = f"http://127.0.0.1:{int(port)}{raw}"
    else:
        candidate = raw

    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.username or parsed.password:
        return None
    hostname = (parsed.hostname or "").lower()
    if hostname not in _ALLOWED_HEALTH_HOSTS:
        return None
    return candidate


class _LocalOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Restrict HTTP redirects during health checks strictly to localhost targets."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        if not resolve_local_health_url(resolved, None):
            raise urllib.error.URLError("Health check redirect blocked (non-local host).")
        return super().redirect_request(req, fp, code, msg, headers, resolved)


_HEALTH_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _LocalOnlyRedirectHandler(),
)


def probe_http_health(url: str, timeout: float = HEALTH_CHECK_TIMEOUT_SECONDS) -> bool:
    """Perform a fast localhost-only HTTP GET health check (2xx -> True)."""
    if not resolve_local_health_url(url, None):
        return False
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": "Statik-HealthCheck"},
    )
    try:
        with _HEALTH_OPENER.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            return status is not None and 200 <= int(status) < 300
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


@dataclass
class ManagedProcess:
    """In-memory runtime tracking record for a Statik node."""

    node_id: str
    workspace_id: str
    name: str
    command: str
    cwd: str
    port: Optional[int] = None
    workspace_root: str = ""
    node_config: dict[str, Any] = field(default_factory=dict)
    auto_restart: bool = False
    restart_count: int = 0
    restart_timestamps: list[float] = field(default_factory=list)
    popen: Optional[subprocess.Popen[str]] = None
    pid: Optional[int] = None
    state: str = "stopped"
    started_at: Optional[str] = None
    started_monotonic: Optional[float] = None
    exit_code: Optional[int] = None
    last_error: Optional[str] = None
    stop_requested: bool = False
    stop_event: threading.Event = field(default_factory=threading.Event)
    ever_healthy: bool = False
    last_health_check_at: Optional[float] = None
    last_health_url: Optional[str] = None
    last_health_ok: Optional[bool] = None
    ps_proc: Optional[psutil.Process] = None
    threads: list[threading.Thread] = field(default_factory=list)


def _split_first_token(command: str) -> tuple[str, str]:
    """Extract the executable token and the remaining raw argument string."""
    stripped = command.strip()
    if not stripped:
        return "", ""
    if stripped[0] in ('"', "'"):
        quote = stripped[0]
        end = stripped.find(quote, 1)
        if end == -1:
            return stripped[1:], ""
        return stripped[1:end], stripped[end + 1 :].lstrip()
    parts = stripped.split(None, 1)
    return parts[0], (parts[1] if len(parts) > 1 else "")


def _is_windows_store_alias(path_str: str) -> bool:
    normalized = path_str.replace("/", "\\").lower()
    return "\\microsoft\\windowsapps\\" in normalized


_CMD_UNSAFE_CHARS = set("&|<>^\r\n\x00")


def resolve_command_for_windows(command: str) -> tuple[str, str]:
    """Validate executable existence and build a Windows-safe command string.

    Returns (launch_command_string, resolved_executable_path).
    """
    exe_token, rest = _split_first_token(command)
    if not exe_token:
        raise ProcessManagerError(
            "Node command is empty.",
            code="EMPTY_COMMAND",
            status_code=400,
        )

    lower_exe = exe_token.lower()
    resolved: Optional[str] = None

    if lower_exe in ("python", "python3", "python.exe", "python3.exe"):
        found = shutil.which(exe_token)
        if found and not _is_windows_store_alias(found):
            resolved = found
        else:
            resolved = sys.executable
    else:
        exe_path = Path(os.path.expandvars(os.path.expanduser(exe_token)))
        if exe_path.is_file():
            resolved = str(exe_path.resolve())
        else:
            resolved = shutil.which(exe_token)

    if not resolved:
        raise ProcessManagerError(
            f"Executable not found on PATH or filesystem: '{exe_token}'.",
            code="BINARY_NOT_FOUND",
            status_code=400,
            detail={"binary": exe_token, "command": command},
        )

    quoted_exe = f'"{resolved}"' if " " in resolved else resolved
    if os.name == "nt" and resolved.lower().endswith((".cmd", ".bat")):
        if any(ch in _CMD_UNSAFE_CHARS for ch in rest) or any(
            ch in _CMD_UNSAFE_CHARS for ch in resolved
        ):
            raise ProcessManagerError(
                "Unsafe shell metacharacters are not allowed in .bat/.cmd commands.",
                code="UNSAFE_COMMAND",
                status_code=400,
            )
        inner = f"{quoted_exe} {rest}".strip()
        cmd_exe = shutil.which("cmd.exe") or "cmd.exe"
        return f'"{cmd_exe}" /c {inner}', resolved

    launch_cmd = f"{quoted_exe} {rest}".strip()
    return launch_cmd, resolved


def validate_cwd(cwd: str, fallback: Optional[str] = None) -> str:
    """Resolve and validate a working directory path on Windows/POSIX."""
    raw = (cwd or fallback or os.getcwd()).strip()
    if (raw.startswith('"') and raw.endswith('"')) or (
        raw.startswith("'") and raw.endswith("'")
    ):
        raw = raw[1:-1].strip()
    if not raw:
        raw = os.getcwd()
    expanded = os.path.expandvars(os.path.expanduser(raw))
    try:
        path = Path(expanded).resolve()
    except OSError as exc:
        raise ProcessManagerError(
            f"Invalid working directory path '{raw}': {exc}",
            code="INVALID_CWD",
            status_code=400,
        ) from exc

    if not path.exists() or not path.is_dir():
        raise ProcessManagerError(
            f"Working directory does not exist: {path}",
            code="INVALID_CWD",
            status_code=400,
            detail={"cwd": str(path)},
        )
    return str(path)


def probe_port(port: int) -> PortProbeResult:
    """Detect whether a local TCP port is currently in use and who owns it."""
    owner_pid: Optional[int] = None
    owner_name: Optional[str] = None

    try:
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == port:
                owner_pid = conn.pid
                if owner_pid:
                    try:
                        owner_name = psutil.Process(owner_pid).name()
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        owner_name = None
                return PortProbeResult(
                    in_use=True,
                    owner_pid=owner_pid,
                    owner_name=owner_name,
                )
    except (psutil.AccessDenied, OSError, RuntimeError):
        pass

    # Fallback active socket check (works even when psutil lacks privileges)
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.15)
                if sock.connect_ex((host, port)) == 0:
                    return PortProbeResult(in_use=True, owner_pid=owner_pid, owner_name=owner_name)
        except OSError:
            pass

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return PortProbeResult(in_use=True, owner_pid=owner_pid, owner_name=owner_name)

    return PortProbeResult(in_use=False)


def kill_process_tree(pid: int, timeout: float = 4.0) -> bool:
    """Cleanly terminate a process tree on Windows using psutil with taskkill /T /F fallback."""
    survivors: list[psutil.Process] = []
    psutil_failed = False

    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        targets = children + [parent]

        for proc in targets:
            try:
                proc.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        _, alive = psutil.wait_procs(targets, timeout=timeout)
        if alive:
            for proc in alive:
                try:
                    proc.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            _, survivors = psutil.wait_procs(alive, timeout=2.0)
    except psutil.NoSuchProcess:
        return True
    except (psutil.AccessDenied, OSError):
        psutil_failed = True

    if os.name == "nt" and (survivors or psutil_failed):
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except OSError:
            pass

    return not psutil.pid_exists(pid)


class ProcessManager:
    """Manages local Statik node processes, port conflicts, and live log streams."""

    def __init__(self, log_buffer_size: int = 500) -> None:
        self._lock = threading.RLock()
        self._processes: dict[str, ManagedProcess] = {}
        self._logs: dict[str, NodeLogBuffer] = {}
        self._log_buffer_size = log_buffer_size

    def get_log_buffer(self, node_id: str) -> NodeLogBuffer:
        with self._lock:
            buf = self._logs.get(node_id)
            if buf is None:
                buf = NodeLogBuffer(maxlen=self._log_buffer_size)
                self._logs[node_id] = buf
            return buf

    def remove_node(self, node_id: str) -> None:
        """Release runtime tracking state and buffered logs for a deleted node."""
        with self._lock:
            self._processes.pop(node_id, None)
            self._logs.pop(node_id, None)

    def _is_alive(self, managed: ManagedProcess) -> bool:
        if managed.popen is not None:
            if managed.popen.poll() is None:
                return True
        if managed.pid is not None:
            try:
                proc = psutil.Process(managed.pid)
                return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return False
        return False

    def _pipe_reader(self, node_id: str, stream_name: str, pipe: Any) -> None:
        log_buf = self.get_log_buffer(node_id)
        try:
            for raw_line in iter(pipe.readline, ""):
                if raw_line == "":
                    break
                log_buf.append(stream_name, raw_line.rstrip("\r\n"))
        except (ValueError, OSError):
            pass
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    def sync_node_config(self, node: dict[str, Any]) -> None:
        """Update cached node configuration on an active ManagedProcess after edits."""
        node_id = node["id"]
        with self._lock:
            managed = self._processes.get(node_id)
            if not managed:
                return
            managed.node_config = dict(node)
            managed.name = node["name"]
            managed.auto_restart = bool(node.get("auto_restart", False))
            managed.last_health_check_at = None

    def _exit_watcher(self, managed: ManagedProcess) -> None:
        popen = managed.popen
        if popen is None:
            return
        exit_code = popen.wait()
        log_buf = self.get_log_buffer(managed.node_id)
        should_auto_restart = False
        limit_exceeded = False

        with self._lock:
            # Ignore stale watcher if node was restarted
            if self._processes.get(managed.node_id) is not managed:
                return
            managed.exit_code = exit_code
            if managed.stop_requested or exit_code == 0:
                managed.state = "stopped"
            else:
                managed.state = "crashed"
                managed.last_error = f"Process exited with code {exit_code}."
                if managed.auto_restart:
                    now = time.monotonic()
                    recent = [
                        t
                        for t in managed.restart_timestamps
                        if now - t < AUTO_RESTART_WINDOW_SECONDS
                    ]
                    managed.restart_timestamps = recent
                    if len(recent) >= AUTO_RESTART_MAX_ATTEMPTS:
                        limit_exceeded = True
                        managed.last_error = (
                            f"Process exited with code {exit_code}. "
                            f"Auto-restart limit reached ({AUTO_RESTART_MAX_ATTEMPTS}/{AUTO_RESTART_MAX_ATTEMPTS} in {int(AUTO_RESTART_WINDOW_SECONDS)}s)."
                        )
                    else:
                        should_auto_restart = True

        log_buf.append("system", f"[Statik] Process exited with code {exit_code}.")

        if limit_exceeded:
            log_buf.append(
                "system",
                f"[Statik] Auto-restart limit reached for '{managed.name}' "
                f"({AUTO_RESTART_MAX_ATTEMPTS}/{AUTO_RESTART_MAX_ATTEMPTS} in {int(AUTO_RESTART_WINDOW_SECONDS)}s).",
            )
            return

        if not should_auto_restart:
            return

        # Back off briefly; stop_node/stop_all wakes this immediately.
        if managed.stop_event.wait(timeout=AUTO_RESTART_DELAY_SECONDS):
            return

        with self._lock:
            if (
                self._processes.get(managed.node_id) is not managed
                or managed.stop_requested
                or not managed.auto_restart
            ):
                return
            now = time.monotonic()
            recent = [
                t
                for t in managed.restart_timestamps
                if now - t < AUTO_RESTART_WINDOW_SECONDS
            ]
            if len(recent) >= AUTO_RESTART_MAX_ATTEMPTS:
                managed.restart_timestamps = recent
                managed.last_error = (
                    f"Process exited with code {exit_code}. "
                    f"Auto-restart limit reached ({AUTO_RESTART_MAX_ATTEMPTS}/{AUTO_RESTART_MAX_ATTEMPTS} in {int(AUTO_RESTART_WINDOW_SECONDS)}s)."
                )
                return
            attempt = len(recent) + 1
            recent.append(now)
            next_restart_count = managed.restart_count + 1
            node_cfg = dict(managed.node_config) if managed.node_config else {
                "id": managed.node_id,
                "workspace_id": managed.workspace_id,
                "name": managed.name,
                "command": managed.command,
                "cwd": managed.cwd,
                "port": managed.port,
                "auto_restart": managed.auto_restart,
            }
            ws_root = managed.workspace_root

        log_buf.append(
            "system",
            f"[Statik] Auto-restarting '{managed.name}' (attempt {attempt}/{AUTO_RESTART_MAX_ATTEMPTS})...",
        )

        try:
            self._spawn_node(
                node_cfg,
                workspace_root=ws_root,
                restart_count=next_restart_count,
                restart_timestamps=recent,
                expected_previous=managed,
            )
        except ProcessManagerError as exc:
            log_buf.append(
                "system",
                f"[Statik] Auto-restart failed for '{managed.name}': {exc.message}",
            )
            with self._lock:
                if self._processes.get(managed.node_id) is managed:
                    managed.state = "crashed"
                    managed.last_error = exc.message

    def start_node(self, node: dict[str, Any], workspace_root: str = "") -> NodeStatusOut:
        """Spawn a local process for the given node definition."""
        node_id = node["id"]
        with self._lock:
            existing = self._processes.get(node_id)
            if existing and self._is_alive(existing):
                status = self.get_status(node)
                status.already_running = True
                return status
            if existing:
                # Cancel any pending auto-restart from a previous crashed instance
                existing.stop_requested = True
                existing.stop_event.set()

        self._spawn_node(
            node,
            workspace_root=workspace_root,
            restart_count=0,
            restart_timestamps=[],
            expected_previous=None,
        )
        return self.get_status(node)

    def _spawn_node(
        self,
        node: dict[str, Any],
        workspace_root: str = "",
        restart_count: int = 0,
        restart_timestamps: Optional[list[float]] = None,
        expected_previous: Optional[ManagedProcess] = None,
    ) -> Optional[ManagedProcess]:
        """Internal process launcher shared by manual start and auto-restart."""
        node_id = node["id"]
        workspace_id = node["workspace_id"]
        name = node["name"]
        command = node.get("command", "")
        port = node.get("port")
        node_env = node.get("env") or {}
        auto_restart = bool(node.get("auto_restart", False))

        cwd = validate_cwd(node.get("cwd", ""), fallback=workspace_root or os.getcwd())
        launch_cmd, _ = resolve_command_for_windows(command)

        if port is not None:
            probe = probe_port(int(port))
            if probe.in_use:
                raise PortConflictError(
                    port=int(port),
                    owner_pid=probe.owner_pid,
                    owner_name=probe.owner_name,
                )

        if expected_previous is not None:
            with self._lock:
                if (
                    self._processes.get(node_id) is not expected_previous
                    or expected_previous.stop_requested
                ):
                    return None

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        for k, v in node_env.items():
            env[str(k)] = str(v)

        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP

        log_buf = self.get_log_buffer(node_id)
        log_buf.append("system", f"[Statik] Starting '{name}': {command}")

        try:
            popen = subprocess.Popen(
                launch_cmd,
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                shell=False,
                creationflags=creationflags,
            )
        except FileNotFoundError as exc:
            raise ProcessManagerError(
                f"Failed to launch command; executable not found: {exc}",
                code="BINARY_NOT_FOUND",
                status_code=400,
            ) from exc
        except OSError as exc:
            raise ProcessManagerError(
                f"Failed to spawn process for '{name}': {exc}",
                code="SPAWN_FAILED",
                status_code=500,
            ) from exc

        ps_proc: Optional[psutil.Process] = None
        try:
            ps_proc = psutil.Process(popen.pid)
            ps_proc.cpu_percent(interval=None)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            ps_proc = None

        managed = ManagedProcess(
            node_id=node_id,
            workspace_id=workspace_id,
            name=name,
            command=command,
            cwd=cwd,
            port=port,
            workspace_root=workspace_root,
            node_config=dict(node),
            auto_restart=auto_restart,
            restart_count=restart_count,
            restart_timestamps=list(restart_timestamps or []),
            popen=popen,
            pid=popen.pid,
            state="running",
            started_at=_utc_now_iso(),
            started_monotonic=time.monotonic(),
            exit_code=None,
            last_error=None,
            stop_requested=False,
            ps_proc=ps_proc,
        )

        # If a manual stop raced with an auto-restart spawn, clean up immediately.
        if expected_previous is not None:
            with self._lock:
                if (
                    self._processes.get(node_id) is not expected_previous
                    or expected_previous.stop_requested
                ):
                    kill_process_tree(popen.pid, timeout=2.0)
                    return None
                self._processes[node_id] = managed
        else:
            with self._lock:
                self._processes[node_id] = managed

        stdout_t = threading.Thread(
            target=self._pipe_reader,
            args=(node_id, "stdout", popen.stdout),
            daemon=True,
            name=f"statik-stdout-{node_id}",
        )
        stderr_t = threading.Thread(
            target=self._pipe_reader,
            args=(node_id, "stderr", popen.stderr),
            daemon=True,
            name=f"statik-stderr-{node_id}",
        )
        watcher_t = threading.Thread(
            target=self._exit_watcher,
            args=(managed,),
            daemon=True,
            name=f"statik-watch-{node_id}",
        )
        managed.threads = [stdout_t, stderr_t, watcher_t]

        stdout_t.start()
        stderr_t.start()
        watcher_t.start()

        log_buf.append("system", f"[Statik] Started '{name}' (PID {popen.pid}).")
        return managed

    def stop_node(self, node: dict[str, Any], timeout: float = 4.0) -> NodeStatusOut:
        """Stop a running node cleanly using recursive process-tree termination."""
        node_id = node["id"]
        with self._lock:
            managed = self._processes.get(node_id)
            if not managed:
                return self.get_status(node)
            managed.stop_requested = True
            managed.stop_event.set()
            pid = managed.pid
            popen = managed.popen

        if pid is not None and self._is_alive(managed):
            log_buf = self.get_log_buffer(node_id)
            log_buf.append("system", f"[Statik] Stopping '{managed.name}' (PID {pid})...")
            kill_process_tree(pid, timeout=timeout)

        if popen is not None:
            try:
                popen.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass
            for t in managed.threads:
                if t.is_alive() and t.name.startswith(("statik-stdout-", "statik-stderr-")):
                    t.join(timeout=1.0)
            for pipe in (popen.stdout, popen.stderr):
                if pipe is not None and not pipe.closed:
                    try:
                        pipe.close()
                    except OSError:
                        pass

        with self._lock:
            if self._processes.get(node_id) is managed:
                managed.state = "stopped"
                if popen is not None and popen.returncode is not None:
                    managed.exit_code = popen.returncode

        return self.get_status(node)

    def _evaluate_health(
        self, managed: Optional[ManagedProcess], resolved_url: Optional[str], alive: bool
    ) -> tuple[str, Optional[str]]:
        """Evaluate HTTP health check status and optional state override for a node."""
        if not alive or managed is None or not resolved_url:
            return "none", None

        now = time.monotonic()
        cached_ok: Optional[bool] = None

        with self._lock:
            if (
                managed.last_health_url == resolved_url
                and managed.last_health_check_at is not None
                and managed.last_health_ok is not None
            ):
                ttl = (
                    HEALTH_CACHE_OK_TTL_SECONDS
                    if managed.last_health_ok
                    else HEALTH_CACHE_FAIL_TTL_SECONDS
                )
                if now - managed.last_health_check_at < ttl:
                    cached_ok = managed.last_health_ok

        if cached_ok is None:
            ok = probe_http_health(resolved_url, timeout=HEALTH_CHECK_TIMEOUT_SECONDS)
            with self._lock:
                managed.last_health_url = resolved_url
                managed.last_health_check_at = time.monotonic()
                managed.last_health_ok = ok
                if ok:
                    managed.ever_healthy = True
                ever_healthy = managed.ever_healthy
                started_mono = managed.started_monotonic
        else:
            ok = cached_ok
            with self._lock:
                ever_healthy = managed.ever_healthy
                started_mono = managed.started_monotonic

        if ok:
            return "healthy", "running"

        elapsed = (
            time.monotonic() - started_mono if started_mono is not None else 0.0
        )
        if not ever_healthy and elapsed < HEALTH_STARTUP_GRACE_SECONDS:
            return "starting", "starting"
        return "unhealthy", "running"

    def get_status(self, node: dict[str, Any]) -> NodeStatusOut:
        """Return live process, port, and health status for a node."""
        node_id = node["id"]
        port = node.get("port")
        health_url = node.get("health_url")
        auto_restart = bool(node.get("auto_restart", False))
        with self._lock:
            managed = self._processes.get(node_id)
            alive = self._is_alive(managed) if managed else False
            pid = managed.pid if (managed and alive) else (managed.pid if managed else None)
            exit_code = None if alive else (managed.exit_code if managed else None)
            started_at = managed.started_at if managed else None
            uptime = (
                round(time.monotonic() - managed.started_monotonic, 2)
                if (managed and alive and managed.started_monotonic is not None)
                else None
            )
            state = "running" if alive else (managed.state if managed else "stopped")
            if not alive and state == "running":
                state = "stopped"
            last_error = managed.last_error if managed else None
            command = managed.command if managed else node.get("command")
            cwd = managed.cwd if managed else node.get("cwd")
            ps_proc = managed.ps_proc if (managed and alive) else None
            restart_count = managed.restart_count if managed else 0

        cpu_percent: Optional[float] = None
        memory_mb: Optional[float] = None
        if alive and pid is not None:
            try:
                proc = ps_proc if ps_proc is not None else psutil.Process(pid)
                with self._lock:
                    cpu_val = float(proc.cpu_percent(interval=None))
                rss_bytes = int(proc.memory_info().rss)
                for child in proc.children(recursive=True):
                    try:
                        rss_bytes += int(child.memory_info().rss)
                    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                        pass
                cpu_percent = round(cpu_val, 1)
                memory_mb = round(rss_bytes / (1024 * 1024), 1)
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                cpu_percent = None
                memory_mb = None

        port_in_use = False
        port_conflict = False
        port_owner_pid: Optional[int] = None
        port_owner_name: Optional[str] = None

        if port is not None:
            probe = probe_port(int(port))
            port_in_use = probe.in_use
            port_owner_pid = probe.owner_pid
            port_owner_name = probe.owner_name
            if probe.in_use:
                if not alive:
                    port_conflict = True
                    if state == "stopped":
                        state = "conflict"
                elif probe.owner_pid is not None and pid is not None:
                    # Check whether the port owner is this node or one of its children
                    owned_pids = {pid}
                    try:
                        owned_pids.update(
                            c.pid for c in psutil.Process(pid).children(recursive=True)
                        )
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                    if probe.owner_pid not in owned_pids:
                        port_conflict = True

        resolved_health_url = resolve_local_health_url(health_url, port)
        health_status, state_override = self._evaluate_health(
            managed, resolved_health_url, alive
        )
        if state_override is not None:
            state = state_override

        return NodeStatusOut(
            node_id=node_id,
            workspace_id=node.get("workspace_id"),
            name=node.get("name"),
            state=state,  # type: ignore[arg-type]
            running=alive,
            pid=pid if alive else None,
            port=port,
            port_in_use=port_in_use,
            port_conflict=port_conflict,
            port_owner_pid=port_owner_pid,
            port_owner_name=port_owner_name,
            exit_code=exit_code,
            started_at=started_at,
            uptime_seconds=uptime,
            cpu_percent=cpu_percent,
            memory_mb=memory_mb,
            command=command,
            cwd=cwd,
            last_error=last_error,
            health_url=health_url,
            health_status=health_status,  # type: ignore[arg-type]
            auto_restart=auto_restart,
            restart_count=restart_count,
        )

    def stop_all(self) -> None:
        """Stop every running process managed by Statik (called on server shutdown)."""
        with self._lock:
            tracked = list(self._processes.values())
            for managed in tracked:
                managed.stop_requested = True
                managed.stop_event.set()
        for managed in tracked:
            if managed.pid is not None and self._is_alive(managed):
                kill_process_tree(managed.pid, timeout=3.0)
                if managed.popen is not None:
                    try:
                        managed.popen.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        pass

    async def stream_logs_sse(
        self,
        node_id: str,
        tail: int = 100,
        follow: bool = True,
        max_events: Optional[int] = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[str]:
        """Yield Server-Sent Events (SSE) frames for a node's live log buffer."""
        log_buf = self.get_log_buffer(node_id)
        loop = asyncio.get_running_loop()
        queue = log_buf.subscribe(loop) if follow else None
        sent = 0
        last_seq = 0

        try:
            history = log_buf.tail(tail)
            for entry in history:
                last_seq = max(last_seq, entry.seq)
                yield self._format_sse(entry)
                sent += 1
                if max_events is not None and sent >= max_events:
                    return

            if not follow or queue is None:
                return

            while True:
                try:
                    entry = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if entry.seq <= last_seq:
                    continue
                last_seq = entry.seq
                yield self._format_sse(entry)
                sent += 1
                if max_events is not None and sent >= max_events:
                    return
        finally:
            if queue is not None:
                log_buf.unsubscribe(queue)

    @staticmethod
    def _format_sse(entry: LogEntry) -> str:
        payload = json.dumps(entry.model_dump(), ensure_ascii=False)
        return f"id: {entry.seq}\nevent: log\ndata: {payload}\n\n"
