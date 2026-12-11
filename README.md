# tommy-creative-mcp

**Tommy Local MCP** is a small, safe local MCP server that lets an MCP client check the health of your
computer, inspect disk and network status, find local files, and open a website in your default browser
for manual work. Everything it does is read-only: it never deletes files, runs shell commands, installs
programs, submits forms, sends email, pays, or fills in personal information.

## Tools

| Tool | What it does | Access |
| --- | --- | --- |
| `check_system_status` | OS, Python, hostname, uptime, CPU, memory and root disk usage | read-only |
| `check_disk_space` | Disk usage for a path (defaults to the home filesystem) | read-only |
| `check_network_status` | DNS lookup of a host plus a TCP connection test to host:port | read-only |
| `find_files` | Find files and folders by name text or glob pattern | read-only |
| `list_recent_files` | List recently modified files, newest first | read-only |
| `open_website` | Open a full `http://` or `https://` URL in the default browser | opens a browser |

`open_website` only launches the browser. The server does not click, type, submit, pay, or send anything
on the page; you log in and work manually.

## Requirements

- Python 3.10 or newer
- An MCP-compatible client that can launch a stdio server
- The `mcp` Python package, **1.x** (`mcp>=1.2.0,<2`), installed automatically as a dependency

### Why `mcp<2`

The server uses `mcp.server.fastmcp.FastMCP`. mcp 2.x renamed that class to `MCPServer`, so an unpinned
install breaks the server at import time. The dependency is therefore pinned to `mcp>=1.2.0,<2`, and
`main()` raises a readable error if the import fails. Moving to the 2.x API is planned as separate work.

## Installation

### Windows (PowerShell)

```powershell
cd $HOME\tommy-creative-mcp
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

If PowerShell blocks the activation script, either allow it for this window only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

or skip activation and call the virtual environment's interpreter directly, which always works:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### macOS / Linux

```bash
cd ~/tommy-creative-mcp
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Runtime dependencies only (no test or lint tools):

```bash
python -m pip install -r requirements.txt
```

## Running the server

Over stdio:

```powershell
# Windows, no activation needed
.\.venv\Scripts\python.exe -m tommy_creative_mcp.server
```

```bash
# macOS / Linux
python -m tommy_creative_mcp.server
```

If the package was installed with `pip install -e .`, the console script works too:

```bash
tommy-creative-mcp
```

## Connecting from an MCP client

Point the client at the virtual environment's Python interpreter by absolute path. A bare `python` can be
the Microsoft Store stub on Windows, or a different interpreter than the one where the package is
installed.

### Windows

Copy `examples/mcp-client-config.json` and replace `<your-user>`:

```json
{
  "mcpServers": {
    "tommy-creative-mcp": {
      "command": "C:\\Users\\<your-user>\\tommy-creative-mcp\\.venv\\Scripts\\python.exe",
      "args": ["-m", "tommy_creative_mcp.server"],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONPATH": "C:\\Users\\<your-user>\\tommy-creative-mcp\\src"
      }
    }
  }
}
```

`PYTHONUTF8=1` keeps file names and paths with Korean or other non-ASCII characters from being misread on
Windows. `PYTHONPATH` points at `src` so the package is found even in clients that do not support a
working-directory field.

### macOS / Linux

See `examples/mcp-client-config.macos-linux.json`:

```json
{
  "mcpServers": {
    "tommy-creative-mcp": {
      "command": "/Users/<you>/tommy-creative-mcp/.venv/bin/python",
      "args": ["-m", "tommy_creative_mcp.server"],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONPATH": "/Users/<you>/tommy-creative-mcp/src"
      }
    }
  }
}
```

## Example tool calls

```json
{"tool": "check_system_status", "arguments": {}}
```

```json
{"tool": "check_disk_space", "arguments": {"path": "~"}}
```

```json
{"tool": "check_network_status", "arguments": {"host": "1.1.1.1", "port": 53, "timeout_seconds": 3}}
```

```json
{"tool": "find_files", "arguments": {"name_pattern": "invoice", "start_path": "~/Documents", "limit": 20, "max_depth": 4}}
```

```json
{"tool": "list_recent_files", "arguments": {"start_path": "~/Downloads", "hours": 48, "limit": 25}}
```

```json
{"tool": "open_website", "arguments": {"url": "https://example.com", "open_in_browser": true}}
```

### `find_files` / `list_recent_files` behaviour

- `max_depth` defaults to `6` and counts levels below `start_path` (the start folder is depth 0).
  Pass `null` for no depth limit. A negative value raises `ValueError`.
- Each call has a **10-second scan budget** (`SCAN_DEADLINE_SEC`). When it runs out the call returns what
  it has instead of hanging on huge trees such as a Windows home folder.
- Results are capped at **100** entries (`limit` defaults to 25 and is clamped to 1–100).
- These directories (and everything below them) are skipped by default:
  `.git`, `.hg`, `.svn`, `.venv`, `venv`, `env`, `.tox`, `.nox`, `node_modules`, `__pycache__`,
  `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `site-packages`, `.ssh`, `.aws`, `.gnupg`, `.azure`,
  `.kube`, `.docker`, `.password-store`, `.cache`, `AppData`, `Library`.
  A search that starts inside one of them still works; only its subdirectories are pruned.
- `stop_reason` tells you whether the scan finished: `"complete"`, `"limit"` (result cap reached), or
  `"time_budget"` (scan budget reached). `truncated` is `true` for the last two.
- Unreadable files are counted in `skipped_error_count` and the first 20 are explained in
  `skipped_errors` as `{"path": ..., "error": "PermissionError: ..."}`.

### `check_network_status` behaviour

- The DNS lookup uses the `host` you pass and reports it back in `dns.host` together with the resolved
  `dns.address`.
- `timeout_seconds` is clamped to 0.1–30.0 and applied to both the DNS lookup and the TCP connect.
  NaN or non-numeric values raise `ValueError`.
- `port` must be an integer from 1 to 65535; anything else raises `ValueError`.
- `online` is `true` only when both the DNS lookup and the TCP connection succeed.

## Security notes

This server is intentionally minimal and read-only.

- **Confirmation is the client's job.** The server cannot prove that a human approved an action; an AI
  client can always send `true` to any parameter it controls. A tool that merely recorded
  "user confirmed" gave a false sense of safety, so it was removed. Sensitive steps (final submit, email
  send, payment, personal-data entry) must be blocked by the MCP client's own permission/approval layer.
- No file deletion, program installation, shell command execution, email sending, form submission,
  payment, or personal-information autofill.
- No credentials or tokens are read or stored.
- File search only reports names, paths, sizes and modification times; it never reads file contents.
- Logs go to **stderr only**. stdout carries the JSON-RPC stdio stream, and writing anything else there
  would corrupt the protocol.

## Development checks

```bash
python -m pip install -e ".[dev]"
ruff check .
python -m pytest -q
python -c "import tommy_creative_mcp.server as s; print(s.mcp)"
```

CI (`.github/workflows/ci.yml`) runs the same lint, tests and import check on Ubuntu and Windows with
Python 3.11 and 3.12, because Windows is the primary target environment.

## Project layout

```
src/tommy_creative_mcp/
  __init__.py    # version, read from installed package metadata
  server.py      # tools, helpers and stdio entry point
tests/
  test_server_tools.py        # tool behaviour and error paths
  test_tools_registration.py  # registered tool names and annotations
examples/
  mcp-client-config.json              # Windows
  mcp-client-config.macos-linux.json  # macOS / Linux
```

The version lives in `pyproject.toml`; `tommy_creative_mcp.__version__` reads the installed metadata, so
there is only one place to bump.

## Future features

- Migration to the mcp 2.x `MCPServer` API
- Browser session helpers after manual login (still no automatic submission)
- Configurable file-search ignore rules
- Optional log level control

## License

MIT — see [LICENSE](LICENSE).
