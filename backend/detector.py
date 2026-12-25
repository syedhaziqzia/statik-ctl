"""Local workspace scanner for Statik.

Scans a local folder (Windows-friendly path normalization) to detect:
- Python / FastAPI backends
- Node / Vite projects
- Static HTML folders
- .git repository metadata
- .env files (variable names only, never secret values)
- Standalone scripts (.ps1, .bat, .cmd, .sh, .py)
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Optional

from backend.schemas import (
    DetectedEnvFile,
    DetectedGitInfo,
    DetectedSummary,
    EdgeCreate,
    NodeCreate,
    WorkspaceScanResponse,
)

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".idea",
    ".vscode",
    "coverage",
    ".tox",
}

ENV_FILENAMES = (
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    ".env.example",
)

SCRIPT_EXTENSIONS = {".ps1", ".bat", ".cmd", ".sh", ".py"}
IGNORED_PY_SCRIPTS = {"__init__.py", "conftest.py", "setup.py"}
INVALID_WIN_PATH_CHARS = set('<>"|?*')
UNSAFE_SCRIPT_NAME_CHARS = set('"\'&|;`$<>^\r\n\x00')


def _strip_url_credentials(url: str) -> str:
    """Remove embedded userinfo (e.g. user:token@) from HTTP(S) git remote URLs."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme in ("http", "https") and (parsed.username or parsed.password):
        host = parsed.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port else host
        return urllib.parse.urlunsplit(
            (parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment)
        )
    return url


class DetectorError(Exception):
    """Structured error raised when a path cannot be scanned."""

    def __init__(self, message: str, code: str = "SCAN_ERROR", status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


def normalize_local_path(raw_path: str) -> Path:
    """Validate and normalize a Windows or POSIX directory path gracefully."""
    if not raw_path or not raw_path.strip():
        raise DetectorError("Path must not be empty.", code="INVALID_PATH", status_code=400)

    cleaned = raw_path.strip()
    if (cleaned.startswith('"') and cleaned.endswith('"')) or (
        cleaned.startswith("'") and cleaned.endswith("'")
    ):
        cleaned = cleaned[1:-1].strip()

    if not cleaned:
        raise DetectorError("Path must not be empty.", code="INVALID_PATH", status_code=400)

    if "\x00" in cleaned:
        raise DetectorError("Path contains null bytes.", code="INVALID_PATH", status_code=400)

    # Check illegal Windows characters (allowing a single drive-letter colon like C:\...)
    check_part = cleaned[2:] if len(cleaned) >= 2 and cleaned[1] == ":" else cleaned
    if any(ch in INVALID_WIN_PATH_CHARS for ch in check_part) or ":" in check_part:
        raise DetectorError(
            f"Path contains invalid Windows filename characters: {raw_path}",
            code="INVALID_PATH",
            status_code=400,
        )

    expanded = os.path.expandvars(os.path.expanduser(cleaned))
    try:
        resolved = Path(expanded).resolve()
    except OSError as exc:
        raise DetectorError(
            f"Unable to resolve path '{raw_path}': {exc}",
            code="INVALID_PATH",
            status_code=400,
        ) from exc

    if not resolved.exists():
        raise DetectorError(
            f"Directory does not exist: {resolved}",
            code="PATH_NOT_FOUND",
            status_code=404,
        )
    if not resolved.is_dir():
        raise DetectorError(
            f"Path is not a directory: {resolved}",
            code="NOT_A_DIRECTORY",
            status_code=400,
        )
    return resolved


def _read_text_safe(path: Path, max_bytes: int = 131072) -> str:
    try:
        with path.open("rb") as fh:
            return fh.read(max_bytes).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _detect_git(root: Path) -> DetectedGitInfo:
    git_entry = root / ".git"
    if not git_entry.exists():
        return DetectedGitInfo(present=False)

    git_dir = git_entry
    if git_entry.is_file():
        content = _read_text_safe(git_entry).strip()
        if content.lower().startswith("gitdir:"):
            target = content.split(":", 1)[1].strip()
            candidate = Path(target)
            resolved_git_dir = (
                candidate.resolve()
                if candidate.is_absolute()
                else (root / candidate).resolve()
            )
            try:
                resolved_git_dir.relative_to(root.resolve())
                git_dir = resolved_git_dir
            except ValueError:
                return DetectedGitInfo(present=True, branch=None, remote=None)

    branch: Optional[str] = None
    head_file = git_dir / "HEAD"
    if head_file.is_file():
        head_text = _read_text_safe(head_file).strip()
        if head_text.startswith("ref:"):
            ref_path = head_text.split(":", 1)[1].strip()
            branch = ref_path.removeprefix("refs/heads/")
        elif head_text:
            branch = head_text[:8]

    remote: Optional[str] = None
    config_file = git_dir / "config"
    if config_file.is_file():
        cfg = _read_text_safe(config_file)
        m = re.search(
            r'\[remote\s+"origin"\][^\[]*?url\s*=\s*(.+)',
            cfg,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if m:
            remote = _strip_url_credentials(m.group(1).splitlines()[0].strip())

    return DetectedGitInfo(present=True, branch=branch, remote=remote)


def _detect_env_files(scan_dirs: list[Path], root: Path) -> list[DetectedEnvFile]:
    found: list[DetectedEnvFile] = []
    seen: set[Path] = set()
    for directory in scan_dirs:
        for filename in ENV_FILENAMES:
            candidate = directory / filename
            if candidate.is_file() and candidate not in seen:
                seen.add(candidate)
                keys: list[str] = []
                for raw_line in _read_text_safe(candidate).splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key = line.split("=", 1)[0].strip()
                    if key.startswith("export "):
                        key = key[7:].strip()
                    if key and key not in keys:
                        keys.append(key)
                rel = str(candidate.relative_to(root))
                found.append(DetectedEnvFile(path=rel, keys=keys))
    return found


def _extract_port_from_script(script_text: str) -> Optional[int]:
    match = re.search(r"(?:--port|-p)\s*[=\s]?\s*(\d{2,5})", script_text)
    if match:
        port = int(match.group(1))
        if 1 <= port <= 65535:
            return port
    return None


def _detect_package_manager(directory: Path, root: Path) -> str:
    for d in (directory, root):
        if (d / "pnpm-lock.yaml").is_file():
            return "pnpm"
        if (d / "yarn.lock").is_file():
            return "yarn"
        if (d / "bun.lockb").is_file() or (d / "bun.lock").is_file():
            return "bun"
    return "npm"


def _allocate_port(preferred: int, used_ports: set[int]) -> int:
    port = max(1, min(65535, preferred))
    for _ in range(65535):
        if port not in used_ports:
            used_ports.add(port)
            return port
        port = 1024 if port >= 65535 else port + 1
    raise DetectorError(
        "No available TCP ports left to allocate.",
        code="NO_FREE_PORT",
        status_code=400,
    )


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "node"


def _candidate_dirs(root: Path) -> list[Path]:
    dirs = [root]
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return dirs
    for child in children:
        if child.is_dir() and child.name not in SKIP_DIRS and not child.name.startswith("."):
            dirs.append(child)
    return dirs


def scan_workspace_path(
    raw_path: str,
    name_override: Optional[str] = None,
) -> WorkspaceScanResponse:
    """Scan a local directory and infer Statik nodes, edges, and workspace metadata."""
    root = normalize_local_path(raw_path)
    suggested_name = (name_override or root.name or "Statik Workspace").strip()
    scan_dirs = _candidate_dirs(root)

    git_info = _detect_git(root)
    env_files = _detect_env_files(scan_dirs, root)
    venv_detected = any(
        (d / name).is_dir() for d in (root, *scan_dirs[1:]) for name in (".venv", "venv")
    )

    stacks: list[str] = []
    nodes: list[NodeCreate] = []
    edges: list[EdgeCreate] = []
    detected_scripts: list[str] = []
    used_ports: set[int] = set()
    used_ids: set[str] = set()
    claimed_py_files: set[Path] = set()
    node_covered_dirs: set[Path] = set()

    def unique_id(base: str) -> str:
        candidate = _slugify(base)
        if candidate not in used_ids:
            used_ids.add(candidate)
            return candidate
        idx = 2
        while f"{candidate}-{idx}" in used_ids:
            idx += 1
        final = f"{candidate}-{idx}"
        used_ids.add(final)
        return final

    def add_stack(label: str) -> None:
        if label not in stacks:
            stacks.append(label)

    # 1. Detect Node / Vite projects
    for directory in scan_dirs:
        pkg_path = directory / "package.json"
        if not pkg_path.is_file():
            continue
        try:
            pkg = json.loads(_read_text_safe(pkg_path))
        except json.JSONDecodeError:
            pkg = {}
        if not isinstance(pkg, dict):
            pkg = {}

        deps: dict[str, object] = {}
        for key in ("dependencies", "devDependencies"):
            section = pkg.get(key)
            if isinstance(section, dict):
                deps.update(section)
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}

        has_vite_config = any(
            (directory / cfg).is_file()
            for cfg in ("vite.config.ts", "vite.config.js", "vite.config.mjs", "vite.config.cjs")
        )
        is_vite = (
            "vite" in deps
            or has_vite_config
            or any("vite" in str(cmd).lower() for cmd in scripts.values())
        )

        pm = _detect_package_manager(directory, root)
        rel_dir = "" if directory == root else directory.name
        label_prefix = pkg.get("name") or (rel_dir or root.name)

        if is_vite:
            add_stack("node")
            add_stack("vite")
            dev_script = str(scripts.get("dev", ""))
            preferred_port = _extract_port_from_script(dev_script) or 5173
            port = _allocate_port(preferred_port, used_ports)
            cmd = f"{pm} run dev" if "dev" in scripts else f"{pm} exec vite --port {port}"
            node_id = unique_id(f"vite-{rel_dir or 'app'}")
            nodes.append(
                NodeCreate(
                    id=node_id,
                    name=f"{label_prefix} (Vite)",
                    kind="vite",
                    command=cmd,
                    cwd=str(directory),
                    port=port,
                    auto_start=True,
                    meta={
                        "package_manager": pm,
                        "scripts": list(scripts.keys()),
                        "relative_dir": rel_dir or ".",
                    },
                )
            )
            node_covered_dirs.add(directory)
        else:
            add_stack("node")
            if "dev" in scripts:
                chosen_script = "dev"
                cmd = f"{pm} run dev"
            elif "start" in scripts:
                chosen_script = "start"
                cmd = f"{pm} start" if pm == "npm" else f"{pm} run start"
            else:
                chosen_script = ""
                entry = pkg.get("main") or "index.js"
                cmd = f"node {entry}"

            preferred_port = _extract_port_from_script(str(scripts.get(chosen_script, ""))) or 3000
            port = _allocate_port(preferred_port, used_ports)
            node_id = unique_id(f"node-{rel_dir or 'app'}")
            nodes.append(
                NodeCreate(
                    id=node_id,
                    name=f"{label_prefix} (Node)",
                    kind="node",
                    command=cmd,
                    cwd=str(directory),
                    port=port,
                    auto_start=True,
                    meta={
                        "package_manager": pm,
                        "scripts": list(scripts.keys()),
                        "relative_dir": rel_dir or ".",
                    },
                )
            )
            node_covered_dirs.add(directory)

    # 2. Detect Python / FastAPI projects
    subdir_has_fastapi = False
    for subdir in scan_dirs:
        if subdir == root:
            continue
        sub_entries = [
            subdir / fname
            for fname in ("main.py", "app.py", "server.py", "asgi.py", "manage.py")
            if (subdir / fname).is_file()
        ]
        if not sub_entries:
            continue
        sub_req = ""
        for manifest in ("requirements.txt", "pyproject.toml", "Pipfile"):
            mpath = subdir / manifest
            if mpath.is_file():
                sub_req += "\n" + _read_text_safe(mpath)
        if "fastapi" in sub_req.lower() or any(
            "fastapi" in _read_text_safe(entry).lower() or "FastAPI(" in _read_text_safe(entry)
            for entry in sub_entries
        ):
            subdir_has_fastapi = True
            break

    for directory in scan_dirs:
        req_text = ""
        has_py_manifest = False
        for manifest in ("requirements.txt", "pyproject.toml", "Pipfile"):
            mpath = directory / manifest
            if mpath.is_file():
                has_py_manifest = True
                req_text += "\n" + _read_text_safe(mpath)

        entry_candidates = [
            directory / fname
            for fname in ("main.py", "app.py", "server.py", "asgi.py", "manage.py")
            if (directory / fname).is_file()
        ]

        if not has_py_manifest and not entry_candidates:
            continue

        rel_dir = "" if directory == root else directory.name
        fastapi_entry: Optional[Path] = None
        fastapi_var = "app"
        is_fastapi = "fastapi" in req_text.lower()

        for entry in entry_candidates:
            src = _read_text_safe(entry)
            if "fastapi" in src.lower() or "FastAPI(" in src:
                is_fastapi = True
                fastapi_entry = entry
                var_match = re.search(r"(\w+)\s*=\s*FastAPI\s*\(", src)
                if var_match:
                    fastapi_var = var_match.group(1)
                break

        if is_fastapi:
            if directory == root and not entry_candidates and subdir_has_fastapi:
                add_stack("python")
                continue
            add_stack("python")
            add_stack("fastapi")
            port = _allocate_port(8000, used_ports)
            if fastapi_entry is None and entry_candidates:
                fastapi_entry = entry_candidates[0]

            if fastapi_entry is not None:
                claimed_py_files.add(fastapi_entry)
                if directory != root and (directory / "__init__.py").is_file():
                    module_ref = f"{directory.name}.{fastapi_entry.stem}:{fastapi_var}"
                    run_cwd = str(root)
                else:
                    module_ref = f"{fastapi_entry.stem}:{fastapi_var}"
                    run_cwd = str(directory)
            else:
                module_ref = "main:app"
                run_cwd = str(directory)

            node_id = unique_id(f"fastapi-{rel_dir or 'api'}")
            nodes.append(
                NodeCreate(
                    id=node_id,
                    name=f"{rel_dir or root.name} (FastAPI)",
                    kind="fastapi",
                    command=f"uvicorn {module_ref} --reload --port {port}",
                    cwd=run_cwd,
                    port=port,
                    auto_start=True,
                    meta={
                        "module": module_ref,
                        "relative_dir": rel_dir or ".",
                    },
                )
            )
            node_covered_dirs.add(directory)
        elif entry_candidates:
            add_stack("python")
            primary = entry_candidates[0]
            claimed_py_files.add(primary)
            if primary.name == "manage.py":
                port = _allocate_port(8000, used_ports)
                cmd = f"python manage.py runserver 127.0.0.1:{port}"
            else:
                port = None
                cmd = f"python {primary.name}"
            node_id = unique_id(f"python-{rel_dir or primary.stem}")
            nodes.append(
                NodeCreate(
                    id=node_id,
                    name=f"{rel_dir or primary.stem} (Python)",
                    kind="python",
                    command=cmd,
                    cwd=str(directory),
                    port=port,
                    auto_start=True,
                    meta={
                        "entrypoint": primary.name,
                        "relative_dir": rel_dir or ".",
                    },
                )
            )
        elif has_py_manifest:
            add_stack("python")

    # 3. Detect Static HTML folders (excluding dirs already handled by Node/Vite)
    for directory in scan_dirs:
        if directory in node_covered_dirs:
            continue
        index_html = directory / "index.html"
        if index_html.is_file():
            add_stack("static")
            rel_dir = "" if directory == root else directory.name
            port = _allocate_port(8080, used_ports)
            node_id = unique_id(f"static-{rel_dir or 'site'}")
            nodes.append(
                NodeCreate(
                    id=node_id,
                    name=f"{rel_dir or root.name} (Static HTML)",
                    kind="static",
                    command=f"python -m http.server {port}",
                    cwd=str(directory),
                    port=port,
                    auto_start=True,
                    meta={
                        "index": "index.html",
                        "relative_dir": rel_dir or ".",
                    },
                )
            )

    # 4. Detect standalone scripts in root and scripts/
    script_dirs = [root]
    scripts_subdir = root / "scripts"
    if scripts_subdir.is_dir():
        script_dirs.append(scripts_subdir)

    for sdir in script_dirs:
        try:
            entries = sorted(sdir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_file():
                continue
            ext = entry.suffix.lower()
            if ext not in SCRIPT_EXTENSIONS:
                continue
            if any(ch in UNSAFE_SCRIPT_NAME_CHARS for ch in entry.name):
                continue
            if ext == ".py" and (
                entry in claimed_py_files or entry.name in IGNORED_PY_SCRIPTS
            ):
                continue

            rel_script = str(entry.relative_to(root))
            detected_scripts.append(rel_script)

            if ext == ".ps1":
                cmd = f'powershell -ExecutionPolicy Bypass -File "{entry.name}"'
            elif ext in (".bat", ".cmd"):
                cmd = f'cmd /c "{entry.name}"'
            elif ext == ".py":
                cmd = f'python "{entry.name}"'
            else:
                cmd = f'bash "{entry.name}"'

            node_id = unique_id(f"script-{entry.stem}")
            nodes.append(
                NodeCreate(
                    id=node_id,
                    name=f"{entry.name}",
                    kind="script",
                    command=cmd,
                    cwd=str(sdir),
                    port=None,
                    auto_start=False,
                    meta={"script_path": rel_script, "extension": ext},
                )
            )

    if detected_scripts:
        add_stack("scripts")

    # 5. Arrange detected nodes on a clean grid and infer frontend -> backend edges
    backend_nodes = [n for n in nodes if n.kind in ("fastapi", "python")]
    frontend_nodes = [n for n in nodes if n.kind in ("vite", "static", "node")]
    script_nodes = [n for n in nodes if n.kind == "script"]
    other_nodes = [
        n
        for n in nodes
        if n not in backend_nodes and n not in frontend_nodes and n not in script_nodes
    ]

    for idx, node in enumerate(backend_nodes):
        node.x = 80.0
        node.y = 80.0 + idx * 250.0
    for idx, node in enumerate(frontend_nodes):
        node.x = 500.0
        node.y = 80.0 + idx * 250.0
    for idx, node in enumerate(other_nodes):
        node.x = 920.0
        node.y = 80.0 + idx * 250.0
    base_y = max((n.y for n in backend_nodes + frontend_nodes + other_nodes), default=80.0) + 260.0
    for idx, node in enumerate(script_nodes):
        node.x = 80.0 + (idx % 3) * 320.0
        node.y = base_y + (idx // 3) * 250.0

    if frontend_nodes and backend_nodes:
        primary_backend = backend_nodes[0]
        for fe in frontend_nodes:
            if fe.id and primary_backend.id:
                edges.append(
                    EdgeCreate(
                        id=f"edge-{fe.id}-{primary_backend.id}",
                        source_node_id=fe.id,
                        target_node_id=primary_backend.id,
                        label="connects to",
                        kind="http",
                    )
                )

    return WorkspaceScanResponse(
        root_path=str(root),
        suggested_name=suggested_name,
        detected=DetectedSummary(
            stacks=stacks,
            git=git_info,
            env_files=env_files,
            scripts=detected_scripts,
            venv_detected=venv_detected,
        ),
        nodes=nodes,
        edges=edges,
        workspace=None,
    )
