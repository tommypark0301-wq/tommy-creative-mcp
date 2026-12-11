"""Tommy Local MCP server package (distribution name: tommy-creative-mcp)."""

from importlib.metadata import PackageNotFoundError, version

__all__ = ["__version__"]

try:
    # pyproject.toml is the single source of truth for the version.
    __version__ = version("tommy-creative-mcp")
except PackageNotFoundError:  # running from a source tree without installation
    __version__ = "0.2.0"
