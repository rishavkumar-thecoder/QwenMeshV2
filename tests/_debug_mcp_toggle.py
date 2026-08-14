"""Debug 11: inspect MCP menu item state; toggle it ON if needed."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

INSPECT_TOGGLE_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const mode = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Select Mode");
  if (!mode) return JSON.stringify({err: "NO_MODE_BTN"});
  mode.click();
  await new Promise(r => setTimeout(r, 900));
  // Find the menu row containing MCP text
  const rows = [...document.querySelectorAll(
    "[role=menuitem], [role=menuitemcheckbox], li, div[class*=item], button")]
    .filter(e => {
      const t = getText(e);
      return /^MCP\\b/.test(t) && t.length < 40 &&
             e.getClientRects().length > 0;
    });
  if (!rows.length) return JSON.stringify({err: "NO_MCP_ROW"});
  const row = rows[rows.length - 1];
  const info = {
    text: getText(row),
    aria_checked: row.getAttribute("aria-checked"),
    data_state: row.getAttribute("data-state"),
    html: row.outerHTML.slice(0, 400)
  };
  return JSON.stringify(info);
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(INSPECT_TOGGLE_JS)
    await cdp.close()
    data = json.loads(raw)
    print(json.dumps(data, indent=2)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
