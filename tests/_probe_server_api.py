"""Probe the mcp 2.0.0 server API (FastMCP is gone; find MCPServer surface)."""
import asyncio
import inspect

import mcp
import mcp.server as srv
from mcp.server.mcpserver import MCPServer

print("mcp file:", mcp.__file__)

# 1) Where does Context live?
ctx_src = None
for modname in ("mcp.server.mcpserver", "mcp.server.mcpserver.context", "mcp.server.context"):
    try:
        mod = __import__(modname, fromlist=["Context"])
        if hasattr(mod, "Context"):
            ctx_src = modname
            break
    except Exception:
        pass
print("Context module:", ctx_src)

# 2) Build a server, register tools with decorator
server = MCPServer(name="probe", instructions="probe server")


@server.tool()
def ping(msg: str) -> str:
    """Echo the message back."""
    return f"pong: {msg}"


@server.tool(name="add")
def add_numbers(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


# 3) Inspect internals: tool manager storage + run method
tm_attr = [a for a in dir(server) if "tool" in a.lower()]
print("tool attrs:", tm_attr)
try:
    print("tool manager type:", type(server.tool_manager))
    print("registered:", list(server.tool_manager._tools.keys()))
except Exception as e:
    print("tool_manager probe:", e)

# 4) Structured output / return types
print("run_stdio_async sig:", inspect.signature(MCPServer.run_stdio_async))
print("call_tool sig:", inspect.signature(MCPServer.call_tool))

# 5) Can we call a tool in-process (no transport)?
async def main() -> None:
    res = await server.call_tool("ping", {"msg": "hello"})
    print("call_tool ping ->", res)
    res2 = await server.call_tool("add", {"a": 2, "b": 3})
    print("call_tool add ->", res2)

asyncio.run(main())
print("PROBE OK")
