"""Central configuration and path resolution for Qwen Mesh v2.

All paths are derived from the project root (the directory containing this
package's parent), making the project portable across machines.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Project root = parent of the qwenmesh/ package directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
MISSIONS_DIR = PROJECT_ROOT / "missions"
LOGS_DIR = DATA_DIR / "logs"
DB_PATH = DATA_DIR / "mesh_bus.db"

# Ensure runtime directories exist on import
for _d in (DATA_DIR, MISSIONS_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


@dataclass
class McpServerConfig:
    """Definition of an external MCP server to manage as a child process."""
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None


@dataclass
class AgentConfig:
    """Definition of a mesh agent."""
    name: str
    role: str = "worker"            # worker | leader
    kind: str = "python"            # python | qwen
    cdp_port: int | None = None     # only for qwen agents
    mcp_servers: list[str] = field(default_factory=list)


def _find_cached_desktop_commander() -> Path | None:
    """Locate a previously npx-cached desktop-commander install (offline fast path)."""
    npx_cache = Path(os.environ.get("LOCALAPPDATA", "")) / "npm-cache" / "_npx"
    if not npx_cache.is_dir():
        return None
    for entry_dir in npx_cache.iterdir():
        candidate = (
            entry_dir / "node_modules" / "@wonderwhy-er"
            / "desktop-commander" / "dist" / "index.js"
        )
        if candidate.is_file():
            return candidate
    return None


def _desktop_commander_config() -> McpServerConfig:
    """Prefer the locally cached package (no network); fall back to npx."""
    cached = _find_cached_desktop_commander()
    if cached is not None:
        return McpServerConfig(
            name="desktop_commander",
            command="node",
            args=[str(cached)],
        )
    return McpServerConfig(
        name="desktop_commander",
        command="npx",
        args=["-y", "@wonderwhy-er/desktop-commander@0.2.46"],
    )


# Default MCP servers the mesh can spawn.
DEFAULT_MCP_SERVERS: dict[str, McpServerConfig] = {
    "desktop_commander": _desktop_commander_config(),
}
