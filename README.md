# tommy-creative-mcp

**Functional purpose:** My Elena Local MCP — a safe, minimal local MCP server for local PC diagnostics and lightweight browser workflow assistance.

This first version intentionally focuses on read-only diagnostics and guarded browser helper structure. It does **not** implement destructive file actions, command execution, real email sending, final submissions, payments, or personal-information autofill.

## Current Features

### Local PC diagnostics

The server exposes these MCP tools:

- `check_system_status` — reports operating system, Python version, hostname, uptime, CPU, memory, and root disk status.
- `check_disk_space` — reports disk usage for a chosen local path, or the home filesystem by default.
- `check_network_status` — performs a basic DNS lookup and TCP connection test without shelling out.
- `find_files` — searches local file and folder names by text or glob-style filename pattern.
- `list_recent_files` — lists recently modified local files under a chosen directory.

### Browser workflow assistance

The server also exposes:

- `open_website` — opens a full `http://` or `https://` URL in the default browser and returns manual-login / next-step guidance.
- `require_user_confirmation` — creates a mandatory human confirmation checkpoint before sensitive actions.

Browser automation is deliberately minimal in this version. The structure is ready for future repeated-click or repeated-input helpers, but this server will not automatically submit forms, send emails, make payments, or fill personal information.

## Security Notes

This project is designed as a safe local MCP starter server.

Not implemented in this version:

- File deletion
- Program installation
- Terminal command execution
- Real email sending
- Final attendance/check-in submission
- Payment
- Personal information autofill

Use `require_user_confirmation` before any future workflow step that could finalize an action, send data, spend money, or expose private information. Login should be performed manually by the user in the browser.

File search tools are read-only, skip common generated folders such as `.git`, `node_modules`, and virtual environments, and cap result counts to avoid runaway output.

## Requirements

- Python 3.10 or newer
- A local MCP-compatible client that can launch a stdio server

Python dependencies are defined in both `pyproject.toml` and `requirements.txt`:

- `mcp`
- `psutil`

## Installation

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

If you do not need development tools, install runtime dependencies only:

```bash
python -m pip install -r requirements.txt
```

## Running the MCP Server

Run the server over stdio:

```bash
python -m tommy_creative_mcp.server
```

If installed as an editable package, you can also run:

```bash
tommy-creative-mcp
```

## Connecting from an MCP Client

Add a server entry like this to your MCP client configuration. Adjust the command and working directory according to your client.

```json
{
  "mcpServers": {
    "my-elena-local-mcp": {
      "command": "python",
      "args": ["-m", "tommy_creative_mcp.server"],
      "env": {}
    }
  }
}
```

A copy is also available at `examples/mcp-client-config.json`.

If your MCP client supports a working-directory field, set it to this repository root or install the package first with `python -m pip install -e .` so Python can resolve `tommy_creative_mcp`.

## Example Tool Calls

These are representative MCP tool arguments a client can send:

```json
{
  "tool": "check_system_status",
  "arguments": {}
}
```

```json
{
  "tool": "check_disk_space",
  "arguments": {"path": "~"}
}
```

```json
{
  "tool": "check_network_status",
  "arguments": {"host": "1.1.1.1", "port": 53, "timeout_seconds": 3}
}
```

```json
{
  "tool": "find_files",
  "arguments": {"name_pattern": "invoice", "start_path": "~/Documents", "limit": 20}
}
```

```json
{
  "tool": "list_recent_files",
  "arguments": {"start_path": "~/Downloads", "hours": 48, "limit": 25}
}
```

```json
{
  "tool": "open_website",
  "arguments": {"url": "https://example.com", "open_in_browser": true}
}
```

```json
{
  "tool": "require_user_confirmation",
  "arguments": {
    "action_description": "Proceed to the final submit button on the attendance page",
    "risk_level": "high",
    "user_confirmed": false
  }
}
```

## Development Checks

Run tests with:

```bash
pytest
```

A quick import check:

```bash
python -c "from tommy_creative_mcp.server import system_status; print(system_status()['server'])"
```

## Future Features

Planned additions, still requiring careful safety review:

- Browser session state helpers after manual login
- Dry-run repeated-click and repeated-input plans
- Explicit confirmation-token workflow for sensitive browser steps
- More detailed network diagnostics
- Configurable file-search ignore rules
- Optional structured logging for local troubleshooting
