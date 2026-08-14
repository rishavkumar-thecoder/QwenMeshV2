"""Debug 4: resolve battle mode, then open the MCP chip panel."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

STEP1_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const pref = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "I prefer this response");
  if (!pref) return "NO_PREF_BUTTON";
  pref.click();
  await new Promise(r => setTimeout(r, 2500));
  const still = [...document.querySelectorAll("button, [role=button]")]
    .some(b => getText(b) === "I prefer this response");
  return "PREFERRED; still_battle=" + still;
})()
"""

STEP2_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  // The MCP chip near the composer contains 'MCP' and 'tools'
  const chip = [...document.querySelectorAll("button, [role=button], div[class*=chip], span")]
    .find(e => /mcp/i.test(getText(e)) && /tools?/i.test(getText(e)));
  if (!chip) return JSON.stringify({err: "NO_MCP_CHIP"});
  chip.click();
  await new Promise(r => setTimeout(r, 1500));
  const pop = [...document.querySelectorAll(
    "[role=dialog], [data-radix-popper-content-wrapper], [class*=popover], [class*=drawer], [class*=panel]")]
    .map(e => (e.innerText || "").trim())
    .filter(t => t.length > 3 && /mcp|tool|server|connect|allow/i.test(t));
  return JSON.stringify({panels: pop.slice(0, 4)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    print("step1:", await cdp.evaluate(STEP1_JS))
    print("step2:", await cdp.evaluate(STEP2_JS))
    await cdp.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
