"""Statik — One-click CLI launcher."""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent


def _safe_print(message: str, *, file=None) -> None:
    """Print text safely even on legacy Windows console encodings (e.g. cp437)."""
    stream = file if file is not None else sys.stdout
    try:
        print(message, file=stream, flush=True)
    except UnicodeEncodeError:
        fallback = message.replace("\u2014", "-").replace("\u2013", "-")
        encoding = getattr(stream, "encoding", None) or "ascii"
        safe = fallback.encode(encoding, errors="replace").decode(encoding, errors="replace")
        print(safe, file=stream, flush=True)


def _display_host(host: str) -> str:
    """Return a browser/probe-reachable host for wildcard bind addresses."""
    if host in ("", "0.0.0.0", "::", "[::]"):
        return "127.0.0.1"
    return host


def _is_port_in_use(host: str, port: int) -> bool:
    """Check whether TCP port is already occupied on the target host."""
    probe_host = _display_host(host)

    # 1. Active listener check via connect_ex
    family = socket.AF_INET6 if ":" in probe_host else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            if sock.connect_ex((probe_host, port)) == 0:
                return True
    except OSError:
        pass

    # 2. Bind availability check (catches listeners bound on wildcard interfaces)
    bind_family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        with socket.socket(bind_family, socket.SOCK_STREAM) as sock:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                except OSError:
                    pass
            sock.bind((host, port))
            return False
    except OSError:
        return True


def _suggest_next_port(host: str, port: int) -> int:
    """Find the next available port after `port`, falling back to port + 1."""
    for candidate in range(port + 1, min(port + 25, 65536)):
        if not _is_port_in_use(host, candidate):
            return candidate
    return port + 1 if port < 65535 else 8001


def _open_browser_when_ready(
    url: str,
    stop_event: threading.Event,
    timeout_seconds: float = 15.0,
) -> None:
    """Poll /api/health in a background thread and open Statik in the default browser."""
    health_url = f"{url}/api/health"
    deadline = time.monotonic() + timeout_seconds

    while not stop_event.is_set() and time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if 200 <= resp.status < 300:
                    webbrowser.open(url)
                    return
        except (urllib.error.URLError, OSError, ValueError):
            pass
        stop_event.wait(0.25)


def build_parser() -> argparse.ArgumentParser:
    """Build the Statik CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="statik.py",
        description="Statik - Visual Workspace & Process Switchboard launcher.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="TCP port to listen on (default: 8000).",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        default=False,
        help="Enable Uvicorn auto-reload for development (default: disabled).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        default=False,
        help="Do not automatically open Statik in the default web browser.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Statik."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not (1 <= args.port <= 65535):
        _safe_print(
            f"Statik error: invalid port {args.port}. Please choose a port between 1 and 65535.",
            file=sys.stderr,
        )
        return 1

    if _is_port_in_use(args.host, args.port):
        next_port = _suggest_next_port(args.host, args.port)
        _safe_print(
            f"Statik error: port {args.port} is already in use on {args.host}.",
            file=sys.stderr,
        )
        _safe_print(
            f"Try running with another port: python statik.py --port {next_port}",
            file=sys.stderr,
        )
        return 1

    try:
        import uvicorn
    except ImportError:
        _safe_print(
            "Statik error: 'uvicorn' is not installed in this Python environment.",
            file=sys.stderr,
        )
        _safe_print(
            "Install dependencies first: pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

    public_host = _display_host(args.host)
    if args.host not in ("127.0.0.1", "localhost", "::1", "[::1]"):
        _safe_print(
            f"Statik warning: binding to non-loopback host '{args.host}'. "
            "Statik has no built-in authentication and should not be exposed to untrusted networks.",
            file=sys.stderr,
        )
    url = f"http://{public_host}:{args.port}"
    _safe_print(f"Statik \u2014 {url}")

    stop_event = threading.Event()
    if not args.no_browser:
        browser_thread = threading.Thread(
            target=_open_browser_when_ready,
            args=(url, stop_event),
            name="statik-browser-opener",
            daemon=True,
        )
        browser_thread.start()

    try:
        uvicorn.run(
            "backend.main:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
        )
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
