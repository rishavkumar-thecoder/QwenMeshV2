"""Navigate the QwenG webview to the settings pages and dump what is
there, hunting for the MCP/connector management UI. Read-only dumps.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

DUMP_JS = """
(async () => {
  await new Promise(r => setTimeout(r, 3500));
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button], a")]
    .map(b => getText(b)).filter(t => t && t.length < 60);
  const body = document.body ? document.body.innerText : "";
  const mcpBits = [...document.querySelectorAll("*")]
    .filter(el => el.children.length === 0 &&
      /mcp|mesh|connector/i.test(el.innerText || ""))
    .slice(0, 30).map(el => ({
      tag: el.tagName, cls: String(el.className).slice(0, 60),
      text: (el.innerText || "").slice(0, 120)}));
  return JSON.stringify({url: location.href,
                         btns: [...new Set(btns)].slice(0, 60),
                         mcpBits,
                         body_head: body.slice(0, 1200)});
})()
"""


async def probe(cdp, url: str) -> None:
    await cdp.send("Page.navigate", {"url": url})
    out = await cdp.evaluate(DUMP_JS)
    data = json.loads(out)
    print(f"\n########## {url} ##########")
    print("final url:", data["url"])
    print("buttons/links:", data["btns"])
    if data["mcpBits"]:
        print("mcp-ish elements:")
        for b in data["mcpBits"]:
            print(f"  <{b['tag']}> cls={b['cls']!r} text={b['text']!r}")
    print("body_head:\n", data["body_head"][:900])


async def main() -> int:
    cdp = CdpClient(PORT, timeout=30.0)
    await cdp.attach_chat()
    for u in ("https://chat.qwen.ai/settings",):
        try:
            await probe(cdp, u)
        except Exception as exc:  # noqa: BLE001
            print("probe err:", exc)
    await cdp.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
