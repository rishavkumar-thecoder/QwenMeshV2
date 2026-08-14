"""Direct MCP call to a fresh mesh-bus stdio server - isolates the
server code + DB from Qwen's proxy layer. If THIS works but Qwen's
tool call doesn't land, the problem is in the app's proxy routing.
"""
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from qwenmesh.config import DB_PATH  # noqa: E402

PY = sys.executable


async def main() -> int:
    params = StdioServerParameters(
        command=PY,
        args=["-m", "qwenmesh.mesh_bus", "--agent-id", "TDIRECT",
              "--db", str(DB_PATH)],
        cwd=str(ROOT))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            print("tools:", [t.name for t in tools.tools])
            payload = json.dumps({"task_id": "qe2_direct",
                                  "status": "done",
                                  "agent": "TDIRECT",
                                  "result": "DIRECT_OK"})
            res = await s.call_tool("send_message", {
                "to_agent": "TESTSINK",
                "msg_type": "result",
                "mission_id": "QWEN_E2E",
                "payload": payload})
            print("isError:", res.is_error)
            txt = res.content[0].text if res.content else None
            print("content:", txt)
    c = sqlite3.connect(DB_PATH)
    rows = c.execute(
        "SELECT msg_id, status, substr(payload, 1, 60) FROM messages "
        "WHERE from_agent='TDIRECT'").fetchall()
    print("DB rows from TDIRECT:", rows)
    if rows:
        mid = rows[-1][0]
        c.execute("DELETE FROM messages WHERE msg_id=?", (mid,))
        c.commit()
        print("cleaned up test message", mid)
        print("\nDIRECT BUS CALL: PASS")
        return 0
    print("\nDIRECT BUS CALL: FAIL (nothing inserted)")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
