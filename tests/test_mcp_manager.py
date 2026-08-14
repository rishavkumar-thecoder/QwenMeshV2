"""Smoke test: spawn desktop_commander over stdio and call a tool."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qwenmesh.mcp_manager import MCPManager


async def main() -> int:
    async with MCPManager() as mgr:
        server = await mgr.spawn_default("desktop_commander")
        print(f"[OK] connected, {len(server.tools)} tools")
        print(f"[OK] sample tools: {server.tools[:6]}")

        out = await mgr.call_tool(
            "desktop_commander",
            "list_directory",
            {"path": r"C:\Users\RAJEEV KUMAR\QwenMeshV2", "depth": 1},
        )
        print("[OK] list_directory result:")
        print(out[:500])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
