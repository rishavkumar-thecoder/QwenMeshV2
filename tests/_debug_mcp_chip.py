"""Debug 8: click the composer's MCP badge chip and dump the panel."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

CLICK_CHIP_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  // exact-text small elements 'MCP' or containing '1 tools'
  const cand = [...document.querySelectorAll("button, [role=button], span, div")]
    .filter(e => {
      const t = getText(e);
      return (t === "MCP" || /^\\d+ tools?$/.test(t)) &&
             e.getClientRects().length > 0;
    })
    .sort((a, b) => (a.innerText || "").length - (b.innerText || "").length);
  if (!cand.length) return JSON.stringify({err: "NO_CHIP"});
  const el = cand[0];
  const clickTarget = el.closest("button, [role=button]") || el;
  clickTarget.click();
  await new Promise(r => setTimeout(r, 1800));
  const panels = [...document.querySelectorAll(
    "[role=dialog], [data-radix-popper-content-wrapper], [class*=modal], [class*=drawer], [class*=popover], [class*=Popover], [class*=menu]")]
    .map(e => (e.innerText || "").trim())
    .filter(t => t.length > 3);
  return JSON.stringify({clicked: getText(el),
                         panels: panels.slice(0, 6)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(CLICK_CHIP_JS)
    await cdp.close()
    data = json.loads(raw)
    if "err" in data:
        print("ERR:", data["err"])
        return 1
    print("clicked:", data["clicked"])
    for i, p in enumerate(data["panels"]):
        print(f"--- panel {i} ---")
        print(p[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
