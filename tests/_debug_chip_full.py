"""Dump the FULL text of every MCP tool-call panel (incl. results)."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

DUMP_JS = """
(() => {
  const panels = [...document.querySelectorAll(
    ".qwen-mcp-tool-call-panel, [class*=tool-call]")];
  const out = panels.slice(-6).map(p =>
    (p.innerText || "").replace(/\\n{2,}/g, "\\n").slice(0, 1200));
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(t => t && /stop|send|allow/i.test(t));
  return JSON.stringify({btns, panels: out});
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=20.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(DUMP_JS)
    await cdp.close()
    import json
    data = json.loads(raw)
    print("BTN:", data["btns"])
    for i, p in enumerate(data["panels"]):
        print(f"\n--- PANEL {i} ---\n{p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
