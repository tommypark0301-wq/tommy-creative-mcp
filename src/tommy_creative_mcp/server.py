"""Tommy Local MCP — safe local diagnostics and browser-helper MCP server.

Project package name: tommy-creative-mcp
Functional name: Tommy Local MCP

Confirmation of sensitive actions is not enforced by this server. It is the MCP
client's permission/approval layer that asks the human and blocks the call.
"""

from __future__ import annotations

import fnmatch
import heapq
import logging
import math
import os
import platform
import shutil
import socket
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

try:  # The package metadata is the single source of truth for the version.
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as _package_version

    try:
        __version__ = _package_version("tommy-creative-mcp")
    except PackageNotFoundError:  # running from a source tree without installation
        __version__ = "0.2.0"
except Exception:  # pragma: no cover - importlib.metadata always exists on 3.10+
    __version__ = "0.2.0"

try:
    import psutil
except Exception:  # pragma: no cover - psutil is a declared dependency
    psutil = None

try:
    from mcp.server.fastmcp import FastMCP
except Exception:  # not installed, or mcp 2.x where FastMCP was renamed to MCPServer
    FastMCP = None

try:
    from mcp.types import ToolAnnotations
except Exception:  # pragma: no cover - only when mcp is not installed
    ToolAnnotations = None


SERVER_NAME = "Tommy Local MCP"
MAX_FILE_RESULTS = 100
DEFAULT_FILE_LIMIT = 25
DEFAULT_RECENT_HOURS = 24
DEFAULT_MAX_DEPTH = 6
SCAN_DEADLINE_SEC = 10.0
MAX_SKIPPED_ERROR_DETAILS = 20
MIN_TIMEOUT_SEC = 0.1
MAX_TIMEOUT_SEC = 30.0

# Case-insensitive directory names that are skipped by default. Secrets, browser
# profiles, caches and OS-managed trees are excluded so file names inside them are
# never reported by accident. A search that starts inside one of them still works;
# only their subdirectories are pruned.
IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "site-packages",
        ".ssh",
        ".aws",
        ".gnupg",
        ".azure",
        ".kube",
        ".docker",
        ".password-store",
        ".cache",
        "appdata",
        "library",
    }
)

MCP_INSTALL_MESSAGE = (
    "The 'mcp' package (1.x) is required to run this server, but it could not be imported. "
    "Install it with: python -m pip install -e .  "
    "mcp 2.x is not supported yet because FastMCP was renamed to MCPServer in that release."
)

logger = logging.getLogger("tommy_creative_mcp")

_STDERR_HANDLER: logging.Handler | None = None


def _configure_logging() -> None:
    """Log to stderr only.

    stdout carries the JSON-RPC stdio stream, so anything written there would
    corrupt the protocol.
    """
    global _STDERR_HANDLER
    if _STDERR_HANDLER is not None:
        return
    _STDERR_HANDLER = logging.StreamHandler(sys.stderr)
    _STDERR_HANDLER.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    logger.addHandler(_STDERR_HANDLER)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class _MissingFastMCP:
    """Placeholder so core functions stay importable before dependencies are installed."""

    def __init__(self, name: str) -> None:
        self.name = name

    def tool(self, *args: Any, **kwargs: Any):
        def decorator(function):
            return function

        return decorator

    def run(self) -> None:
        raise RuntimeError(MCP_INSTALL_MESSAGE)


mcp = FastMCP(SERVER_NAME) if FastMCP is not None else _MissingFastMCP(SERVER_NAME)

READ_ONLY_ANNOTATIONS = ToolAnnotations(readOnlyHint=True) if ToolAnnotations else None
OPEN_WORLD_ANNOTATIONS = (
    ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
    if ToolAnnotations
    else None
)


def _utc_iso(timestamp: float | None = None) -> str:
    """Return a UTC ISO-8601 string for a Unix timestamp or now."""
    dt = datetime.fromtimestamp(timestamp if timestamp is not None else time.time(), tz=timezone.utc)
    return dt.isoformat()


def _virtual_memory() -> Any:
    """Return memory statistics using psutil when available, with a stdlib fallback.

    The fallback sets ``degraded=True`` because it cannot produce real numbers on
    Windows (``os.sysconf`` does not exist there) and therefore reports zeros.
    """
    if psutil is not None:
        return psutil.virtual_memory()

    has_sysconf = hasattr(os, "sysconf")
    page_size = os.sysconf("SC_PAGE_SIZE") if has_sysconf else 0
    total_pages = os.sysconf("SC_PHYS_PAGES") if has_sysconf else 0
    available_pages = os.sysconf("SC_AVPHYS_PAGES") if has_sysconf else 0
    total = int(page_size * total_pages) if page_size and total_pages else 0
    available = int(page_size * available_pages) if page_size and available_pages else 0
    used = max(0, total - available)
    percent = round((used / total) * 100, 1) if total else 0.0
    return SimpleNamespace(
        total=total,
        available=available,
        used=used,
        percent=percent,
        degraded=True,
    )


def _disk_usage(path: str) -> Any:
    """Return disk usage using psutil when available, with a stdlib fallback."""
    if psutil is not None:
        return psutil.disk_usage(path)
    usage = shutil.disk_usage(path)
    percent = round((usage.used / usage.total) * 100, 1) if usage.total else 0.0
    return SimpleNamespace(total=usage.total, used=usage.used, free=usage.free, percent=percent)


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


def _normalize_max_depth(max_depth: int | None) -> int | None:
    """Validate the depth limit; ``None`` means no depth limit."""
    if max_depth is None:
        return None
    depth = int(max_depth)
    if depth < 0:
        raise ValueError("max_depth must be 0 or greater, or None for no limit")
    return depth


def _is_ignored_dir(directory: str) -> bool:
    return directory.lower() in IGNORED_DIRS


def _scanned_dir_names(dir_names: list[str]) -> list[str]:
    return [directory for directory in dir_names if not _is_ignored_dir(directory)]


def _file_record_from_stat(path: Path, stat: os.stat_result) -> dict[str, Any]:
    return {
        "path": str(path),
        "name": path.name,
        "is_dir": path.is_dir(),
        "size_bytes": stat.st_size,
        "modified_at": _utc_iso(stat.st_mtime),
    }


def _file_record(path: Path) -> dict[str, Any]:
    """Build a JSON-friendly file record, tolerating files that disappear mid-scan."""
    return _file_record_from_stat(path, path.stat())


def _record_skipped_error(errors: list[dict[str, str]], path: Path, exc: OSError) -> None:
    if len(errors) < MAX_SKIPPED_ERROR_DETAILS:
        errors.append({"path": str(path), "error": f"{type(exc).__name__}: {exc}"})


def system_status() -> dict[str, Any]:
    """Collect operating-system, CPU, memory, and root-disk status."""
    memory = _virtual_memory()
    root_disk = _disk_usage(Path.home().anchor or "/")
    boot_time = _boot_time()
    return {
        "server": SERVER_NAME,
        "server_version": __version__,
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
            "source": "psutil" if psutil is not None else "stdlib-fallback",
            "degraded": bool(getattr(memory, "degraded", False)),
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


def _resolve_host(host: str, timeout: float) -> str:
    """Resolve a hostname with a hard timeout.

    ``socket.gethostbyname`` has no timeout argument, so the lookup runs in a
    short-lived worker thread and is abandoned when the deadline passes.
    """
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tommy-dns")
    try:
        future = executor.submit(socket.gethostbyname, host)
        return future.result(timeout=timeout)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def network_status(host: str = "1.1.1.1", port: int = 53, timeout_seconds: float = 3.0) -> dict[str, Any]:
    """Check DNS and TCP connectivity without running shell commands."""
    host_text = str(host).strip()
    if not host_text:
        raise ValueError("host is required")

    try:
        requested_timeout = float(timeout_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout_seconds must be a number") from exc
    if math.isnan(requested_timeout):
        raise ValueError("timeout_seconds must be a number")
    timeout = max(MIN_TIMEOUT_SEC, min(requested_timeout, MAX_TIMEOUT_SEC))

    try:
        port_number = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError("port must be an integer between 1 and 65535") from exc
    if not 1 <= port_number <= 65535:
        raise ValueError("port must be between 1 and 65535")

    started = time.perf_counter()
    dns_ok = False
    dns_address = None
    dns_error = None
    tcp_ok = False
    tcp_error = None

    try:
        dns_address = _resolve_host(host_text, timeout)
        dns_ok = True
    except (FutureTimeoutError, TimeoutError):
        dns_error = f"DNS lookup timed out after {timeout} seconds"
    except (OSError, OverflowError, ValueError) as exc:
        dns_error = f"{type(exc).__name__}: {exc}"

    try:
        with socket.create_connection((host_text, port_number), timeout=timeout):
            tcp_ok = True
    except (OSError, OverflowError, ValueError) as exc:
        tcp_error = f"{type(exc).__name__}: {exc}"

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    logger.debug("network_status host=%s port=%s dns_ok=%s tcp_ok=%s", host_text, port_number, dns_ok, tcp_ok)
    return {
        "checked_at": _utc_iso(),
        "dns": {"ok": dns_ok, "host": host_text, "address": dns_address, "error": dns_error},
        "tcp": {"ok": tcp_ok, "host": host_text, "port": port_number, "error": tcp_error},
        "online": dns_ok and tcp_ok,
        "timeout_seconds": timeout,
        "elapsed_ms": elapsed_ms,
    }


def search_files(
    name_pattern: str,
    start_path: str | None = None,
    limit: int | None = None,
    max_depth: int | None = DEFAULT_MAX_DEPTH,
) -> dict[str, Any]:
    """Find files and folders by name pattern under a starting directory.

    The search is read-only, skips sensitive/noisy directories, stops after
    ``SCAN_DEADLINE_SEC`` seconds or ``max_depth`` levels, and caps results.
    ``stop_reason`` tells the caller whether the tree was scanned completely.
    """
    if not name_pattern or not name_pattern.strip():
        raise ValueError("name_pattern is required")

    depth_limit = _normalize_max_depth(max_depth)
    root = _safe_expand_path(start_path)
    if not root.exists():
        raise ValueError(f"start_path does not exist: {root}")
    if not root.is_dir():
        raise ValueError(f"start_path must be a directory: {root}")

    max_results = _clamp_limit(limit)
    pattern = name_pattern.strip().lower()
    results: list[dict[str, Any]] = []
    skipped_errors: list[dict[str, str]] = []
    skipped_error_count = 0
    scanned = 0
    deadline = time.monotonic() + SCAN_DEADLINE_SEC
    stop_reason = "complete"

    def result() -> dict[str, Any]:
        return {
            "searched_path": str(root),
            "pattern": name_pattern,
            "limit": max_results,
            "max_depth": depth_limit,
            "time_budget_seconds": SCAN_DEADLINE_SEC,
            "truncated": stop_reason != "complete",
            "stop_reason": stop_reason,
            "scanned_entries": scanned,
            "skipped_error_count": skipped_error_count,
            "skipped_errors": skipped_errors,
            "results": results,
        }

    for current_root, dir_names, file_names in os.walk(root, topdown=True, onerror=lambda _: None):
        current = Path(current_root)
        dir_names[:] = _scanned_dir_names(dir_names)
        if depth_limit is not None and len(current.relative_to(root).parts) >= depth_limit:
            dir_names[:] = []

        for entry_name in [*file_names, *dir_names]:
            if time.monotonic() > deadline:
                stop_reason = "time_budget"
                return result()

            scanned += 1
            if pattern in entry_name.lower() or fnmatch.fnmatch(entry_name.lower(), pattern):
                path = current / entry_name
                try:
                    results.append(_file_record(path))
                except OSError as exc:
                    skipped_error_count += 1
                    _record_skipped_error(skipped_errors, path, exc)
                if len(results) >= max_results:
                    stop_reason = "limit"
                    return result()

    return result()


def recent_files(
    start_path: str | None = None,
    hours: int = DEFAULT_RECENT_HOURS,
    limit: int | None = None,
    max_depth: int | None = DEFAULT_MAX_DEPTH,
) -> dict[str, Any]:
    """List recently modified files under a directory, newest first."""
    depth_limit = _normalize_max_depth(max_depth)
    root = _safe_expand_path(start_path)
    if not root.exists():
        raise ValueError(f"start_path does not exist: {root}")
    if not root.is_dir():
        raise ValueError(f"start_path must be a directory: {root}")

    max_results = _clamp_limit(limit)
    window_hours = max(1, int(hours))
    cutoff = time.time() - window_hours * 3600
    candidates: list[tuple[float, dict[str, Any]]] = []
    skipped_errors: list[dict[str, str]] = []
    skipped_error_count = 0
    scanned = 0
    deadline = time.monotonic() + SCAN_DEADLINE_SEC
    stop_reason = "complete"

    def result() -> dict[str, Any]:
        newest = heapq.nlargest(max_results, candidates, key=lambda item: item[0])
        return {
            "searched_path": str(root),
            "hours": window_hours,
            "limit": max_results,
            "max_depth": depth_limit,
            "time_budget_seconds": SCAN_DEADLINE_SEC,
            "truncated": stop_reason != "complete",
            "stop_reason": stop_reason,
            "scanned_files": scanned,
            "skipped_error_count": skipped_error_count,
            "skipped_errors": skipped_errors,
            "results": [record for _, record in newest],
        }

    for current_root, dir_names, file_names in os.walk(root, topdown=True, onerror=lambda _: None):
        current = Path(current_root)
        dir_names[:] = _scanned_dir_names(dir_names)
        if depth_limit is not None and len(current.relative_to(root).parts) >= depth_limit:
            dir_names[:] = []

        for file_name in file_names:
            if time.monotonic() > deadline:
                stop_reason = "time_budget"
                return result()

            scanned += 1
            path = current / file_name
            try:
                stat = path.stat()
                if stat.st_mtime >= cutoff:
                    candidates.append((stat.st_mtime, _file_record_from_stat(path, stat)))
            except OSError as exc:
                skipped_error_count += 1
                _record_skipped_error(skipped_errors, path, exc)

    if len(candidates) > max_results:
        stop_reason = "limit"
    return result()


def browser_open(url: str, open_in_browser: bool = True) -> dict[str, Any]:
    """Open an HTTP(S) website and return next-step safety guidance."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only full http:// or https:// URLs are allowed")

    opened = False
    error = None
    reason = None
    if not open_in_browser:
        reason = "open_in_browser was False, so no browser was launched"
    else:
        try:
            opened = bool(webbrowser.open(url, new=2, autoraise=True))
            if not opened:
                reason = "No usable web browser was found, or the browser refused to open the URL"
        except webbrowser.Error as exc:
            error = str(exc)
            reason = "The browser reported an error while opening the URL"
        except Exception as exc:  # pragma: no cover - defensive
            error = f"{type(exc).__name__}: {exc}"
            reason = "Unexpected error while launching the browser"

    logger.debug("open_website url=%s opened=%s reason=%s", url, opened, reason)
    return {
        "url": url,
        "opened": opened,
        "error": error,
        "reason": reason,
        "next_steps": [
            "If the site requires login, log in manually in the browser.",
            (
                "Sensitive steps (submit, send, payment, personal data) must be approved by the MCP "
                "client's own permission layer; this server cannot verify that a human confirmed."
            ),
            "This server does not click, type, submit, pay, or send email.",
        ],
    }


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def check_system_status() -> dict[str, Any]:
    """Check OS, CPU, memory, and root-disk status for the local computer."""
    return system_status()


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def check_disk_space(path: str | None = None) -> dict[str, Any]:
    """Check disk usage for a local path. Defaults to the user's home filesystem."""
    return disk_space(path)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def check_network_status(
    host: str = "1.1.1.1",
    port: int = 53,
    timeout_seconds: float = 3.0,
) -> dict[str, Any]:
    """Check DNS and TCP network connectivity for a host and port."""
    return network_status(host=host, port=port, timeout_seconds=timeout_seconds)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def find_files(
    name_pattern: str,
    start_path: str | None = None,
    limit: int | None = None,
    max_depth: int | None = DEFAULT_MAX_DEPTH,
) -> dict[str, Any]:
    """Find local files or folders by filename text or glob pattern."""
    return search_files(name_pattern=name_pattern, start_path=start_path, limit=limit, max_depth=max_depth)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def list_recent_files(
    start_path: str | None = None,
    hours: int = DEFAULT_RECENT_HOURS,
    limit: int | None = None,
    max_depth: int | None = DEFAULT_MAX_DEPTH,
) -> dict[str, Any]:
    """List recently modified local files, sorted newest first."""
    return recent_files(start_path=start_path, hours=hours, limit=limit, max_depth=max_depth)


@mcp.tool(annotations=OPEN_WORLD_ANNOTATIONS)
def open_website(url: str, open_in_browser: bool = True) -> dict[str, Any]:
    """Open a website in the default browser, with safe manual-login guidance."""
    return browser_open(url=url, open_in_browser=open_in_browser)


def main() -> None:
    """Run the MCP server over stdio."""
    if FastMCP is None:
        raise RuntimeError(MCP_INSTALL_MESSAGE)
    _configure_logging()
    logger.info("%s %s starting over stdio", SERVER_NAME, __version__)
    mcp.run()


if __name__ == "__main__":
    main()
