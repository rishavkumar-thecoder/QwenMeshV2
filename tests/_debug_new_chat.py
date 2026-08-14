"""Debug 5: open a fresh chat and inspect composer/MCP affordances."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

NEW_CHAT_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btn = [...document.querySelectorAll("button, [role=button], a, div[role=button]")]
    .find(b => getText(b) === "New Chat");
  if (!btn) return "NO_NEW_CHAT";
  btn.click();
  await new Promise(r => setTimeout(r, 2000));
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(t => t && t.length < 60);
  const mcpEls = [...document.querySelectorAll("*")]
    .filter(e => e.children.length <= 2 &&
      /mcp|allow|tool/i.test(getText(e)) && getText(e).length < 80)
    .map(e => getText(e));
  const input = [...document.querySelectorAll(
    'div[contenteditable="true"], [role="textbox"], textarea')]
    .map(el => ({tag: el.tagName, ph: el.getAttribute("data-placeholder"),
                 vis: el.getClientRects().length > 0}));
  return JSON.stringify({buttons: [...new Set(btns)].slice(0, 40),
                         mcp_els: [...new Set(mcpEls)].slice(0, 20),
                         inputs: input.slice(0, 5)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(NEW_CHAT_JS)
    await cdp.close()
    try:
        data = json.loads(raw)
        print("buttons:", data["buttons"])
        print("mcp-ish:", data["mcp_els"])
        print("inputs:", data["inputs"])
    except (json.JSONDecodeError, TypeError):
        print(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
