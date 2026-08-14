"""MCP Manager - spawn and control MCP servers as child processes.

This is the core of Qwen Mesh v2. It uses the official `mcp` Python SDK to
launch MCP servers over stdio (JSON-RPC) and call their tools directly,
with no Qwen/Electron involvement required.
"""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Generous timeout: npx may need to download packages on first run.
INIT_TIMEOUT = timedelta(seconds=90)

from .config import DEFAULT_MCP_SERVERS, McpServerConfig
from .logger import get_logger

log = get_logger("mcp_manager")


class ToolCallError(RuntimeError):
    """Raised when an MCP tool reports an error result (isError=true)."""


@dataclass
class ManagedServer:
    """A single MCP server connection kept alive via an AsyncExitStack."""
    name: str
    params: StdioServerParameters
    stack: AsyncExitStack = field(default_factory=AsyncExitStack)
    session: ClientSession | None = None
    tools: list[str] = field(default_factory=list)
    connected: bool = False

    async def connect(self) -> None:
        read, write = await self.stack.enter_async_context(
            stdio_client(self.params)
        )
        self.session = await self.stack.enter_async_context(
            ClientSession(read, write, read_timeout_seconds=INIT_TIMEOUT.total_seconds())
        )
        await self.session.initialize()
        listing = await self.session.list_tools()
        self.tools = [t.name for t in listing.tools]
        self.connected = True
        log.info("Connected to MCP server '%s' (%d tools)", self.name, len(self.tools))

    async def close(self) -> None:
        try:
            await self.stack.aclose()
        except Exception as exc:  # noqa: BLE001
            log.warning("Error closing '%s': %s", self.name, exc)
        finally:
            self.connected = False
            self.session = None


def _to_params(cfg: McpServerConfig) -> StdioServerParameters:
    """Convert our config dataclass into the SDK's server parameters."""
    return StdioServerParameters(
        command=cfg.command,
        args=cfg.args,
        env=cfg.env or None,
        cwd=cfg.cwd,
    )


class MCPManager:
    """Manages a pool of long-lived MCP server connections."""

    def __init__(self) -> None:
        self._servers: dict[str, ManagedServer] = {}
        self._lock = asyncio.Lock()

    async def spawn(self, cfg: McpServerConfig, reconnect: bool = False) -> ManagedServer:
        """Start (or reconnect) an MCP server and register it in the pool."""
        async with self._lock:
            if cfg.name in self._servers and self._servers[cfg.name].connected:
                if not reconnect:
                    return self._servers[cfg.name]
                await self._servers[cfg.name].close()

            server = ManagedServer(name=cfg.name, params=_to_params(cfg))
            await server.connect()
            self._servers[cfg.name] = server
            return server

    async def spawn_default(self, name: str) -> ManagedServer:
        """Spawn one of the built-in default servers by name."""
        if name not in DEFAULT_MCP_SERVERS:
            raise KeyError(f"Unknown default MCP server: {name}")
        return await self.spawn(DEFAULT_MCP_SERVERS[name])

    def get(self, name: str) -> ManagedServer:
        if name not in self._servers or not self._servers[name].connected:
            raise RuntimeError(f"MCP server '{name}' is not connected")
        return self._servers[name]

    async def list_tools(self, name: str) -> list[str]:
        return self.get(name).tools

    async def call_tool(
        self,
        server: str,
        tool: str,
        arguments: dict | None = None,
        timeout: float | None = None,
    ) -> str:
        """Call a tool on a managed server and return concatenated text output."""
        managed = self.get(server)
        assert managed.session is not None
        result = await managed.session.call_tool(
            tool,
            arguments or {},
            read_timeout_seconds=timeout or INIT_TIMEOUT.total_seconds(),
        )
        parts: list[str] = []
        for block in result.content:
            text = getattr(block, "text", None)
            if text is not None:
                parts.append(text)
        text_out = "\n".join(parts) if parts else str(result.content)
        if getattr(result, "isError", False):
            raise ToolCallError(text_out)
        return text_out

    async def shutdown(self, name: str) -> None:
        async with self._lock:
            server = self._servers.pop(name, None)
        if server:
            await server.close()
            log.info("Shut down MCP server '%s'", name)

    async def shutdown_all(self) -> None:
        names = list(self._servers.keys())
        for name in names:
            await self.shutdown(name)

    def status(self) -> dict[str, dict]:
        return {
            name: {
                "connected": s.connected,
                "tools": len(s.tools),
                "command": s.params.command,
            }
            for name, s in self._servers.items()
        }

    async def __aenter__(self) -> "MCPManager":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.shutdown_all()
