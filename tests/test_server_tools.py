from pathlib import Path

import pytest

from tommy_creative_mcp.server import (
    browser_open,
    disk_space,
    recent_files,
    search_files,
    system_status,
    user_confirmation,
)


def test_system_status_has_expected_sections():
    result = system_status()

    assert result["server"] == "My Elena Local MCP"
    assert result["os"]["system"]
    assert result["cpu"]["logical_cores"] >= 1
    assert result["memory"]["total_bytes"] > 0


def test_disk_space_for_temp_directory(tmp_path):
    result = disk_space(str(tmp_path))

    assert result["path"] == str(tmp_path.resolve())
    assert result["total_bytes"] > 0
    assert result["free_bytes"] >= 0


def test_find_files_by_name(tmp_path):
    target = tmp_path / "elena-notes.txt"
    target.write_text("hello", encoding="utf-8")

    result = search_files("elena", str(tmp_path), limit=5)

    assert result["truncated"] is False
    assert [Path(item["path"]).name for item in result["results"]] == ["elena-notes.txt"]


def test_recent_files_lists_new_file(tmp_path):
    target = tmp_path / "recent.txt"
    target.write_text("new", encoding="utf-8")

    result = recent_files(str(tmp_path), hours=1, limit=10)

    assert any(Path(item["path"]).name == "recent.txt" for item in result["results"])


def test_open_website_requires_http_url():
    with pytest.raises(ValueError):
        browser_open("javascript:alert(1)", open_in_browser=False)


def test_open_website_can_skip_actual_browser_open():
    result = browser_open("https://example.com", open_in_browser=False)

    assert result["opened"] is False
    assert "manual" in " ".join(result["next_steps"]).lower()


def test_user_confirmation_defaults_to_stop():
    result = user_confirmation("Submit attendance form")

    assert result["allowed_to_continue"] is False
    assert result["status"] == "awaiting_user_confirmation"
    assert "final attendance/check-in submission" in result["never_auto_perform"]
