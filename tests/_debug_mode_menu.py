"""Debug 2: open the 'Select Mode' menu and look for MCP/tools UI."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

OPEN_MODE_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btn = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Select Mode");
  if (!btn) return "NO_MODE_BUTTON";
  btn.click();
  await new Promise(r => setTimeout(r, 800));
  const pop = [...document.querySelectorAll(
    "[role=menu], [role=listbox], [role=dialog], [data-radix-popper-content-wrapper], .menu, [class*=dropdown], [class*=popover]")]
    .map(e => e.innerText).filter(Boolean);
  const mcpRefs = [...document.querySelectorAll("*")]
    .filter(e => e.children.length === 0 &&
      /mcp|tool|server/i.test(e.textContent || ""))
    .map(e => (e.textContent || "").trim())
    .filter(t => t.length < 80);
  return JSON.stringify({menus: pop.slice(0, 6),
                         mcp_refs: [...new Set(mcpRefs)].slice(0, 30)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=25.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(OPEN_MODE_JS)
    print(raw)
    await cdp.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
