"""Debug 9: click MCP chip, then screenshot the webview via CDP."""
import asyncio
import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

OUT = ROOT / "data" / "debug_mcp_panel.png"

CLICK_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const cand = [...document.querySelectorAll("button, [role=button], span, div")]
    .filter(e => getText(e) === "MCP" && e.getClientRects().length > 0)
    .sort((a, b) => (a.innerText || "").length - (b.innerText || "").length);
  if (!cand.length) return "NO_CHIP";
  (cand[0].closest("button, [role=button]") || cand[0]).click();
  return "CLICKED";
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    print("chip:", await cdp.evaluate(CLICK_JS))
    await asyncio.sleep(2.5)
    shot = await cdp.send("Page.captureScreenshot", {"format": "png"})
    OUT.write_bytes(base64.b64decode(shot["data"]))
    print("saved:", OUT)
    await cdp.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
