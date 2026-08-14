"""Debug 14: click the 'N tools' badge and dump any resulting panel."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

CLICK_TOOLS_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const cand = [...document.querySelectorAll("button, [role=button], span, div")]
    .filter(e => /^\\d+ tools?$/.test(getText(e)) &&
                 e.getClientRects().length > 0)
    .sort((a, b) => (a.innerText || "").length - (b.innerText || "").length);
  if (!cand.length) return JSON.stringify({err: "NO_TOOLS_BADGE"});
  (cand[0].closest("button, [role=button]") || cand[0]).click();
  await new Promise(r => setTimeout(r, 2000));
  const body = document.body.innerText;
  const pop = [...document.querySelectorAll(
    "[role=dialog], [data-radix-popper-content-wrapper], [class*=modal], [class*=drawer], [class*=popover], [class*=Popover], [class*=dropdown]")]
    .map(e => (e.innerText || "").trim())
    .filter(t => t.length > 3);
  return JSON.stringify({url: location.href,
                         panels: pop.slice(0, 6),
                         tail: body.slice(-600)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(CLICK_TOOLS_JS)
    await cdp.close()
    data = json.loads(raw)
    if "err" in data:
        print("ERR:", data["err"])
        return 1
    print("url:", data["url"])
    for i, p in enumerate(data["panels"]):
        print(f"--- panel {i} ---")
        print(p[:2000])
    print("--- tail ---")
    print(data["tail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
