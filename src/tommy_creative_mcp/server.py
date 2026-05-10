"""Safe local MCP server for diagnostics and lightweight browser assistance.

Project package name: tommy-creative-mcp
Functional name: My Elena Local MCP
"""

from __future__ import annotations

import fnmatch
import importlib.util
import os
import platform
import shutil
import socket
import time
import uuid
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

if importlib.util.find_spec("psutil") is not None:
    import psutil
else:
    psutil = None

if importlib.util.find_spec("mcp") is not None:
    from mcp.server.fastmcp import FastMCP
else:
    FastMCP = None

SERVER_NAME = "My Elena Local MCP"
MAX_FILE_RESULTS = 100
DEFAULT_FILE_LIMIT = 25
DEFAULT_RECENT_HOURS = 24

class _MissingFastMCP:
    """Small placeholder so core functions remain importable before dependency install."""

    def __init__(self, name: str) -> None:
        self.name = name

    def tool(self):
        def decorator(function):
            return function

        return decorator

    def run(self) -> None:
        raise RuntimeError(
            "The 'mcp' package is required to run this server. "
            "Install dependencies with: python -m pip install -e ."
        )


mcp = FastMCP(SERVER_NAME) if FastMCP is not None else _MissingFastMCP(SERVER_NAME)
_PENDING_CONFIRMATIONS: dict[str, dict[str, Any]] = {}


def _utc_iso(timestamp: float | None = None) -> str:
    """Return a UTC ISO-8601 string for a Unix timestamp or now."""
    dt = datetime.fromtimestamp(timestamp if timestamp is not None else time.time(), tz=timezone.utc)
    return dt.isoformat()



def _virtual_memory() -> Any:
    """Return memory statistics using psutil when available, with a stdlib fallback."""
    if psutil is not None:
        return psutil.virtual_memory()

    page_size = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 0
    total_pages = os.sysconf("SC_PHYS_PAGES") if hasattr(os, "sysconf") else 0
    available_pages = os.sysconf("SC_AVPHYS_PAGES") if hasattr(os, "sysconf") else 0
    total = int(page_size * total_pages) if page_size and total_pages else 0
    available = int(page_size * available_pages) if page_size and available_pages else 0
    used = max(0, total - available)
    percent = round((used / total) * 100, 1) if total else 0.0
    return type(
        "MemoryStats",
        (),
        {"total": total, "available": available, "used": used, "percent": percent},
    )()


def _disk_usage(path: str) -> Any:
    """Return disk usage using psutil when available, with a stdlib fallback."""
    if psutil is not None:
        return psutil.disk_usage(path)
    usage = shutil.disk_usage(path)
    percent = round((usage.used / usage.total) * 100, 1) if usage.total else 0.0
    return type(
        "DiskUsage",
        (),
        {"total": usage.total, "used": usage.used, "free": usage.free, "percent": percent},
    )()


def _boot_time() -> float:
    """Return boot time when psutil is installed, otherwise now as a safe fallback."""
    if psutil is not None:
        return psutil.boot_time()
    return time.time()


def _cpu_count(logical: bool = True) -> int | None:
    """Return CPU count using psutil when available, with os.cpu_count fallback."""
    if psutil is not None:
        return psutil.cpu_count(logical=logical)
    return os.cpu_count()


def _cpu_percent() -> float | None:
    """Return current CPU percent when psutil is installed."""
    if psutil is not None:
        return psutil.cpu_percent(interval=0.2)
    return None

def _safe_expand_path(path: str | None) -> Path:
    """Expand a user-provided path without creating or modifying anything."""
    base = path or str(Path.home())
    return Path(base).expanduser().resolve()


def _clamp_limit(limit: int | None) -> int:
    """Keep result limits bounded so accidental broad searches stay responsive."""
    if limit is None:
        return DEFAULT_FILE_LIMIT
    return max(1, min(int(limit), MAX_FILE_RESULTS))


def _file_record(path: Path) -> dict[str, Any]:
    """Build a JSON-friendly file record, tolerating files that disappear mid-scan."""
    stat = path.stat()
    return {
        "path": str(path),
        "name": path.name,
        "is_dir": path.is_dir(),
        "size_bytes": stat.st_size,
        "modified_at": _utc_iso(stat.st_mtime),
    }


def system_status() -> dict[str, Any]:
    """Collect operating-system, CPU, memory, and root-disk status."""
    memory = _virtual_memory()
    root_disk = _disk_usage(Path.home().anchor or "/")
    boot_time = _boot_time()
    return {
        "server": SERVER_NAME,
        "checked_at": _utc_iso(),
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
            "hostname": socket.gethostname(),
            "boot_time": _utc_iso(boot_time),
            "uptime_seconds": int(time.time() - boot_time),
        },
        "cpu": {
            "physical_cores": _cpu_count(logical=False),
            "logical_cores": _cpu_count(logical=True),
            "current_percent": _cpu_percent(),
            "load_average": os.getloadavg() if hasattr(os, "getloadavg") else None,
        },
        "memory": {
            "total_bytes": memory.total,
            "available_bytes": memory.available,
            "used_bytes": memory.used,
            "percent": memory.percent,
        },
        "root_disk": {
            "total_bytes": root_disk.total,
            "used_bytes": root_disk.used,
            "free_bytes": root_disk.free,
            "percent": root_disk.percent,
        },
    }


def disk_space(path: str | None = None) -> dict[str, Any]:
    """Return disk usage for a path without changing the filesystem."""
    target = _safe_expand_path(path)
    if not target.exists():
        raise ValueError(f"Path does not exist: {target}")
    usage = _disk_usage(str(target))
    return {
        "checked_at": _utc_iso(),
        "path": str(target),
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "percent": usage.percent,
    }


def network_status(host: str = "1.1.1.1", port: int = 53, timeout_seconds: float = 3.0) -> dict[str, Any]:
    """Check DNS and TCP connectivity without running shell commands."""
    started = time.perf_counter()
    dns_ok = False
    dns_error = None
    tcp_ok = False
    tcp_error = None

    try:
        socket.gethostbyname("example.com")
        dns_ok = True
    except OSError as exc:
        dns_error = str(exc)

    try:
        with socket.create_connection((host, int(port)), timeout=float(timeout_seconds)):
            tcp_ok = True
    except OSError as exc:
        tcp_error = str(exc)

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "checked_at": _utc_iso(),
        "dns": {"ok": dns_ok, "test_domain": "example.com", "error": dns_error},
        "tcp": {"ok": tcp_ok, "host": host, "port": int(port), "error": tcp_error},
        "online": dns_ok and tcp_ok,
        "elapsed_ms": elapsed_ms,
    }


def search_files(name_pattern: str, start_path: str | None = None, limit: int | None = None) -> dict[str, Any]:
    """Find files by name pattern under a starting directory.

    The search is read-only, skips inaccessible paths, and caps returned results.
    """
    if not name_pattern or not name_pattern.strip():
        raise ValueError("name_pattern is required")

    root = _safe_expand_path(start_path)
    if not root.exists():
        raise ValueError(f"start_path does not exist: {root}")
    if not root.is_dir():
        raise ValueError(f"start_path must be a directory: {root}")

    max_results = _clamp_limit(limit)
    pattern = name_pattern.strip().lower()
    results: list[dict[str, Any]] = []
    scanned = 0
    skipped_errors = 0

    for current_root, dir_names, file_names in os.walk(root, topdown=True, onerror=lambda _: None):
        # Avoid very noisy/generated directories by default while still allowing explicit searches inside them.
        dir_names[:] = [
            directory
            for directory in dir_names
            if directory not in {".git", "node_modules", "__pycache__", ".venv", "venv"}
        ]
        for entry_name in [*file_names, *dir_names]:
            scanned += 1
            if pattern in entry_name.lower() or fnmatch.fnmatch(entry_name.lower(), pattern):
                path = Path(current_root) / entry_name
                try:
                    results.append(_file_record(path))
                except OSError:
                    skipped_errors += 1
                if len(results) >= max_results:
                    return {
                        "searched_path": str(root),
                        "pattern": name_pattern,
                        "limit": max_results,
                        "truncated": True,
                        "scanned_entries": scanned,
                        "skipped_errors": skipped_errors,
                        "results": results,
                    }

    return {
        "searched_path": str(root),
        "pattern": name_pattern,
        "limit": max_results,
        "truncated": False,
        "scanned_entries": scanned,
        "skipped_errors": skipped_errors,
        "results": results,
    }


def recent_files(start_path: str | None = None, hours: int = DEFAULT_RECENT_HOURS, limit: int | None = None) -> dict[str, Any]:
    """List recently modified files under a directory, newest first."""
    root = _safe_expand_path(start_path)
    if not root.exists():
        raise ValueError(f"start_path does not exist: {root}")
    if not root.is_dir():
        raise ValueError(f"start_path must be a directory: {root}")

    max_results = _clamp_limit(limit)
    cutoff = time.time() - max(1, int(hours)) * 3600
    candidates: list[dict[str, Any]] = []
    scanned = 0
    skipped_errors = 0

    for current_root, dir_names, file_names in os.walk(root, topdown=True, onerror=lambda _: None):
        dir_names[:] = [
            directory
            for directory in dir_names
            if directory not in {".git", "node_modules", "__pycache__", ".venv", "venv"}
        ]
        for file_name in file_names:
            scanned += 1
            path = Path(current_root) / file_name
            try:
                stat = path.stat()
                if stat.st_mtime >= cutoff:
                    candidates.append(_file_record(path))
            except OSError:
                skipped_errors += 1

    candidates.sort(key=lambda item: item["modified_at"], reverse=True)
    return {
        "searched_path": str(root),
        "hours": max(1, int(hours)),
        "limit": max_results,
        "truncated": len(candidates) > max_results,
        "scanned_files": scanned,
        "skipped_errors": skipped_errors,
        "results": candidates[:max_results],
    }


def browser_open(url: str, open_in_browser: bool = True) -> dict[str, Any]:
    """Open an HTTP(S) website and return next-step safety guidance."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only full http:// or https:// URLs are allowed")

    opened = False
    error = None
    if open_in_browser:
        try:
            opened = bool(webbrowser.open(url, new=2, autoraise=True))
        except webbrowser.Error as exc:
            error = str(exc)

    return {
        "url": url,
        "opened": opened,
        "error": error,
        "next_steps": [
            "If the site requires login, log in manually in the browser.",
            "Use require_user_confirmation before final submit, email send, payment, or personal-data entry.",
            "This first version does not perform automatic clicking, typing, submission, payment, or email sending.",
        ],
    }


def user_confirmation(action_description: str, user_confirmed: bool = False, risk_level: str = "medium") -> dict[str, Any]:
    """Create or acknowledge a required human confirmation checkpoint."""
    if not action_description or not action_description.strip():
        raise ValueError("action_description is required")

    confirmation_id = str(uuid.uuid4())
    record = {
        "id": confirmation_id,
        "action_description": action_description.strip(),
        "risk_level": risk_level,
        "created_at": _utc_iso(),
        "status": "confirmed" if user_confirmed else "awaiting_user_confirmation",
    }
    _PENDING_CONFIRMATIONS[confirmation_id] = record

    return {
        **record,
        "allowed_to_continue": bool(user_confirmed),
        "message": (
            "User explicitly confirmed; continue only with the described action."
            if user_confirmed
            else "Stop here and ask the user to confirm before continuing."
        ),
        "never_auto_perform": [
            "file deletion",
            "program installation",
            "terminal command execution",
            "real email sending",
            "final attendance/check-in submission",
            "payment",
            "personal information autofill",
        ],
    }


@mcp.tool()
def check_system_status() -> dict[str, Any]:
    """Check OS, CPU, memory, and root-disk status for the local computer."""
    return system_status()


@mcp.tool()
def check_disk_space(path: str | None = None) -> dict[str, Any]:
    """Check disk usage for a local path. Defaults to the user's home filesystem."""
    return disk_space(path)


@mcp.tool()
def check_network_status(host: str = "1.1.1.1", port: int = 53, timeout_seconds: float = 3.0) -> dict[str, Any]:
    """Check basic DNS and TCP network connectivity."""
    return network_status(host=host, port=port, timeout_seconds=timeout_seconds)


@mcp.tool()
def find_files(name_pattern: str, start_path: str | None = None, limit: int | None = None) -> dict[str, Any]:
    """Find local files or folders by filename text or glob pattern."""
    return search_files(name_pattern=name_pattern, start_path=start_path, limit=limit)


@mcp.tool()
def list_recent_files(start_path: str | None = None, hours: int = DEFAULT_RECENT_HOURS, limit: int | None = None) -> dict[str, Any]:
    """List recently modified local files, sorted newest first."""
    return recent_files(start_path=start_path, hours=hours, limit=limit)


@mcp.tool()
def open_website(url: str, open_in_browser: bool = True) -> dict[str, Any]:
    """Open a website in the default browser, with safe manual-login guidance."""
    return browser_open(url=url, open_in_browser=open_in_browser)


@mcp.tool()
def require_user_confirmation(action_description: str, user_confirmed: bool = False, risk_level: str = "medium") -> dict[str, Any]:
    """Require human confirmation before sensitive browser or workflow actions."""
    return user_confirmation(
        action_description=action_description,
        user_confirmed=user_confirmed,
        risk_level=risk_level,
    )


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
