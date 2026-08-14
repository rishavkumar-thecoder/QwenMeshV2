"""Probe v5: full LOCAL_MCP_SERVER schema dump (read-only).

Prints every entry's top-level fields (tools collapsed to names) so we
can clone the exact schema when adding our own server.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

JS = """
(() => localStorage.getItem("LOCAL_MCP_SERVER"))()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=20.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(JS)
    await cdp.close()
    if not raw:
        print("LOCAL_MCP_SERVER is empty/missing")
        return 1
    entries = json.loads(raw)
    print(f"{len(entries)} entries\n")
    for e in entries:
        tools = e.get("tools") or []
        summary = {k: v for k, v in e.items() if k != "tools"}
        print(json.dumps(summary, indent=1, ensure_ascii=False))
        print(f"   tools ({len(tools)}): "
              f"{[t.get('name') for t in tools][:12]}")
        print("-" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
