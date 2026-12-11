"""The server must register exactly the documented tools, with useful annotations."""

import asyncio

import pytest

from tommy_creative_mcp import server
from tommy_creative_mcp.server import mcp

EXPECTED_TOOLS = {
    "check_system_status",
    "check_disk_space",
    "check_network_status",
    "find_files",
    "list_recent_files",
    "open_website",
}


def _tools_by_name():
    return {tool.name: tool for tool in asyncio.run(mcp.list_tools())}


def test_all_tools_registered():
    assert set(_tools_by_name()) == EXPECTED_TOOLS


def test_confirmation_tool_is_not_registered():
    # Confirmation cannot be enforced server-side, so the decorative tool was removed.
    assert "require_user_confirmation" not in _tools_by_name()


def test_read_only_tools_are_annotated():
    tools = _tools_by_name()

    for name in EXPECTED_TOOLS - {"open_website"}:
        annotations = tools[name].annotations
        assert annotations is not None, name
        assert annotations.readOnlyHint is True, name


def test_open_website_is_marked_open_world():
    annotations = _tools_by_name()["open_website"].annotations

    assert annotations is not None
    assert annotations.readOnlyHint is False
    assert annotations.openWorldHint is True
    assert annotations.destructiveHint is False


def test_main_reports_missing_or_incompatible_mcp(monkeypatch):
    # Simulates mcp 2.x, where `mcp.server.fastmcp` no longer exists.
    monkeypatch.setattr(server, "FastMCP", None)

    with pytest.raises(RuntimeError, match="mcp"):
        server.main()
