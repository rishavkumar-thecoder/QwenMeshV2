"""Debug 13: click MCP menu item, then check if composer badge returns."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

TOGGLE_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const mode = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Select Mode");
  if (!mode) return JSON.stringify({err: "NO_MODE_BTN"});
  mode.click();
  await new Promise(r => setTimeout(r, 900));
  const leaf = [...document.querySelectorAll(
    "div.mode-select-dropdown-item, [role=menuitem], div, span")]
    .filter(e => getText(e) === "MCP" && e.getClientRects().length > 0)
    .pop();
  if (!leaf) return JSON.stringify({err: "NO_MCP_ITEM"});
  leaf.click();
  await new Promise(r => setTimeout(r, 1500));
  // close menu by pressing Escape
  document.dispatchEvent(new KeyboardEvent("keydown",
    {key: "Escape", bubbles: true}));
  await new Promise(r => setTimeout(r, 700));
  const body = document.body.innerText;
  const badge = /MCP[\\s\\S]{0,20}?\\d+ tools?/m.exec(body);
  return JSON.stringify({
    clicked: true,
    badge_found: !!badge,
    badge: badge ? badge[0].replace(/\\s+/g, " ") : null,
    url: location.href,
    composer_tail: body.slice(-300)
  });
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(TOGGLE_JS)
    await cdp.close()
    print(json.dumps(json.loads(raw), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
