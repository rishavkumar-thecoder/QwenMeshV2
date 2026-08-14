"""Debug 12: enumerate ALL CDP targets; probe non-chat ones for MCP UI."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient, cdp_targets  # noqa: E402

BODY_JS = """
(() => {
  const body = document.body ? document.body.innerText : "";
  return JSON.stringify({title: document.title, url: location.href,
                         body: body.slice(0, 800)});
})()
"""


async def main() -> int:
    targets = await cdp_targets(9227)
    print(f"{len(targets)} targets:")
    for t in targets:
        print(" -", t.get("type"), "|", t.get("title", "")[:40],
              "|", t.get("url", "")[:90])
    for t in targets:
        if "chat.qwen.ai" in t.get("url", "") and t.get("type") == "webview":
            continue
        if not t.get("webSocketDebuggerUrl"):
            continue
        try:
            import websockets
            cdp = CdpClient(9227)
            cdp._ws = await websockets.connect(
                t["webSocketDebuggerUrl"], max_size=50 * 1024 * 1024)
            cdp._reader_task = asyncio.create_task(cdp._reader())
            raw = await cdp.evaluate(BODY_JS)
            await cdp.close()
            print("=== target:", t.get("url", "")[:90])
            print(raw[:900])
        except Exception as exc:  # noqa: BLE001
            print("probe failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
