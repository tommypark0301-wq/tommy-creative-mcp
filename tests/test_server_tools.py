import contextlib
import socket
import threading
from pathlib import Path

import pytest

from tommy_creative_mcp import __version__ as package_version
from tommy_creative_mcp import server
from tommy_creative_mcp.server import (
    browser_open,
    disk_space,
    network_status,
    recent_files,
    search_files,
    system_status,
)

# --- system / disk -----------------------------------------------------------


def test_system_status_has_expected_sections():
    result = system_status()

    assert result["server"] == "Tommy Local MCP"
    assert result["server_version"] == package_version
    assert result["os"]["system"]
    assert result["cpu"]["logical_cores"] >= 1
    assert result["memory"]["total_bytes"] > 0
    assert result["memory"]["degraded"] is False


def test_memory_fallback_is_marked_degraded(monkeypatch):
    monkeypatch.setattr(server, "psutil", None)

    memory = server._virtual_memory()
    result = system_status()

    assert memory.degraded is True
    assert result["memory"]["degraded"] is True
    assert result["memory"]["source"] == "stdlib-fallback"


def test_disk_space_for_temp_directory(tmp_path):
    result = disk_space(str(tmp_path))

    assert Path(result["path"]).resolve() == tmp_path.resolve()
    assert result["total_bytes"] > 0
    assert result["free_bytes"] >= 0


def test_disk_space_missing_path_raises(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        disk_space(str(tmp_path / "nope"))


# --- find_files --------------------------------------------------------------


def test_find_files_by_name(tmp_path):
    target = tmp_path / "elena-notes.txt"
    target.write_text("hello", encoding="utf-8")

    result = search_files("elena", str(tmp_path), limit=5)

    assert result["truncated"] is False
    assert result["stop_reason"] == "complete"
    assert [Path(item["path"]).name for item in result["results"]] == ["elena-notes.txt"]


def test_find_files_missing_path_raises(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        search_files("x", str(tmp_path / "nope"))


def test_find_files_requires_name_pattern(tmp_path):
    with pytest.raises(ValueError, match="name_pattern"):
        search_files("   ", str(tmp_path))


def test_find_files_limit_sets_stop_reason(tmp_path):
    for index in range(5):
        (tmp_path / f"match-{index}.txt").write_text("x", encoding="utf-8")

    result = search_files("match", str(tmp_path), limit=2)

    assert result["limit"] == 2
    assert len(result["results"]) == 2
    assert result["truncated"] is True
    assert result["stop_reason"] == "limit"


def test_find_files_respects_max_depth(tmp_path):
    deep = tmp_path / "one" / "two"
    deep.mkdir(parents=True)
    (deep / "deep-file.txt").write_text("x", encoding="utf-8")

    shallow = search_files("deep-file", str(tmp_path), max_depth=1)
    bounded = search_files("deep-file", str(tmp_path), max_depth=2)

    assert shallow["results"] == []
    assert shallow["stop_reason"] == "complete"
    assert [Path(item["path"]).name for item in bounded["results"]] == ["deep-file.txt"]


def test_find_files_rejects_negative_max_depth(tmp_path):
    with pytest.raises(ValueError, match="max_depth"):
        search_files("x", str(tmp_path), max_depth=-1)


def test_find_files_skips_sensitive_directories(tmp_path):
    secret_dir = tmp_path / ".ssh"
    secret_dir.mkdir()
    (secret_dir / "id_rsa").write_text("secret", encoding="utf-8")
    (tmp_path / "id_rsa_notes.txt").write_text("ok", encoding="utf-8")

    result = search_files("id_rsa", str(tmp_path))

    paths = [Path(item["path"]) for item in result["results"]]
    assert [path.name for path in paths] == ["id_rsa_notes.txt"]
    assert all(".ssh" not in path.parts for path in paths)


def test_find_files_stops_when_time_budget_is_exhausted(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    monkeypatch.setattr(server, "SCAN_DEADLINE_SEC", -1.0)

    result = search_files("a", str(tmp_path))

    assert result["stop_reason"] == "time_budget"
    assert result["truncated"] is True
    assert result["results"] == []


def test_find_files_reports_skipped_error_reasons(tmp_path, monkeypatch):
    (tmp_path / "bad.txt").write_text("x", encoding="utf-8")

    def fail(_path):
        raise PermissionError("denied")

    monkeypatch.setattr(server, "_file_record", fail)

    result = search_files("bad", str(tmp_path))

    assert result["results"] == []
    assert result["skipped_error_count"] == 1
    assert result["skipped_errors"][0]["path"].endswith("bad.txt")
    assert "PermissionError" in result["skipped_errors"][0]["error"]


# --- list_recent_files -------------------------------------------------------


def test_recent_files_lists_new_file(tmp_path):
    target = tmp_path / "recent.txt"
    target.write_text("new", encoding="utf-8")

    result = recent_files(str(tmp_path), hours=1, limit=10)

    assert result["stop_reason"] == "complete"
    assert any(Path(item["path"]).name == "recent.txt" for item in result["results"])


def test_recent_files_limit_sets_stop_reason(tmp_path):
    for index in range(5):
        (tmp_path / f"recent-{index}.txt").write_text("x", encoding="utf-8")

    result = recent_files(str(tmp_path), hours=1, limit=2)

    assert result["truncated"] is True
    assert result["stop_reason"] == "limit"
    assert len(result["results"]) == 2


def test_recent_files_missing_path_raises(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        recent_files(str(tmp_path / "nope"))


# --- check_network_status ----------------------------------------------------


def test_network_status_uses_given_host(monkeypatch):
    resolved = []

    def fake_gethostbyname(host):
        resolved.append(host)
        return "203.0.113.9"

    monkeypatch.setattr(server.socket, "gethostbyname", fake_gethostbyname)
    monkeypatch.setattr(server.socket, "create_connection", lambda *args, **kwargs: contextlib.nullcontext())

    result = network_status(host="example.org", port=443, timeout_seconds=2)

    assert resolved == ["example.org"]
    assert result["dns"] == {
        "ok": True,
        "host": "example.org",
        "address": "203.0.113.9",
        "error": None,
    }
    assert result["tcp"]["host"] == "example.org"
    assert result["tcp"]["port"] == 443
    assert result["timeout_seconds"] == 2.0
    assert result["online"] is True


def test_network_status_reports_dns_failure(monkeypatch):
    def fail(_host):
        raise socket.gaierror("name or service not known")

    monkeypatch.setattr(server.socket, "gethostbyname", fail)
    monkeypatch.setattr(server.socket, "create_connection", lambda *args, **kwargs: contextlib.nullcontext())

    result = network_status(host="missing.invalid")

    assert result["dns"]["ok"] is False
    assert result["dns"]["address"] is None
    assert "gaierror" in result["dns"]["error"]
    assert result["online"] is False


def test_network_status_times_out_dns_lookup(monkeypatch):
    release = threading.Event()

    def slow_lookup(_host):
        release.wait(5)
        return "127.0.0.1"

    monkeypatch.setattr(server.socket, "gethostbyname", slow_lookup)
    monkeypatch.setattr(server.socket, "create_connection", lambda *args, **kwargs: contextlib.nullcontext())

    try:
        result = network_status(host="slow.example", timeout_seconds=0.1)
    finally:
        release.set()

    assert result["dns"]["ok"] is False
    assert "timed out" in result["dns"]["error"]


@pytest.mark.parametrize("port", [0, -1, 65536, 100000])
def test_network_status_rejects_invalid_port(port):
    with pytest.raises(ValueError, match="port"):
        network_status(port=port)


def test_network_status_clamps_timeout(monkeypatch):
    monkeypatch.setattr(server.socket, "gethostbyname", lambda host: "127.0.0.1")
    monkeypatch.setattr(server.socket, "create_connection", lambda *args, **kwargs: contextlib.nullcontext())

    assert network_status(timeout_seconds=float("inf"))["timeout_seconds"] == server.MAX_TIMEOUT_SEC
    assert network_status(timeout_seconds=0.001)["timeout_seconds"] == server.MIN_TIMEOUT_SEC


def test_network_status_rejects_non_numeric_timeout():
    with pytest.raises(ValueError, match="timeout_seconds"):
        network_status(timeout_seconds=float("nan"))

    with pytest.raises(ValueError, match="timeout_seconds"):
        network_status(timeout_seconds="soon")


def test_network_status_requires_host():
    with pytest.raises(ValueError, match="host"):
        network_status(host="  ")


# --- open_website ------------------------------------------------------------


def test_open_website_requires_http_url():
    with pytest.raises(ValueError):
        browser_open("javascript:alert(1)", open_in_browser=False)


def test_open_website_can_skip_actual_browser_open():
    result = browser_open("https://example.com", open_in_browser=False)

    assert result["opened"] is False
    assert "open_in_browser" in result["reason"]
    assert "manual" in " ".join(result["next_steps"]).lower()


def test_open_website_reports_reason_when_browser_is_unavailable(monkeypatch):
    monkeypatch.setattr(server.webbrowser, "open", lambda *args, **kwargs: False)

    result = browser_open("https://example.com")

    assert result["opened"] is False
    assert result["error"] is None
    assert "No usable web browser" in result["reason"]


def test_open_website_reports_browser_error(monkeypatch):
    def boom(*args, **kwargs):
        raise server.webbrowser.Error("no display")

    monkeypatch.setattr(server.webbrowser, "open", boom)

    result = browser_open("https://example.com")

    assert result["opened"] is False
    assert "no display" in result["error"]
    assert result["reason"]
