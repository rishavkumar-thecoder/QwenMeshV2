"""Resume probe v2: what does QwenG's chat webview show + where is the
per-chat tool-enable state stored? Read-only.

Dumps: targets, buttons, MCP leaf elements, body tail, localStorage
entries mentioning mcp/tool/enable, sessionStorage, IndexedDB names.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient, cdp_targets  # noqa: E402

PORT = 9227

DUMP_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(Boolean);
  const body = document.body ? document.body.innerText : "";
  const dialogs = [...document.querySelectorAll(
    "[role=dialog], .modal, [class*=modal], [class*=dialog]")
    ].map(d => (d.innerText || "").slice(0, 300));
  const mcpBits = [...document.querySelectorAll("*")]
    .filter(el => el.children.length === 0 &&
      /mcp|\\d+ tools?/i.test(el.innerText || ""))
    .slice(0, 25).map(el => ({
      tag: el.tagName, cls: String(el.className).slice(0, 60),
      text: (el.innerText || "").slice(0, 100)}));
  // storage inspection
  const ls = {};
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (/mcp|tool|enable|connector|server/i.test(k)) {
        ls[k] = String(localStorage.getItem(k)).slice(0, 600);
      }
    }
  } catch (e) { ls.__err = String(e); }
  const ss = {};
  try {
    for (let i = 0; i < sessionStorage.length; i++) {
      const k = sessionStorage.key(i);
      ss[k] = String(sessionStorage.getItem(k)).slice(0, 200);
    }
  } catch (e) { ss.__err = String(e); }
  let idb = [];
  try {
    if (indexedDB.databases) {
      // async; skip - handled separately
    }
    idb = "see separate probe";
  } catch (e) { idb = String(e); }
  return JSON.stringify({
    title: document.title,
    url: location.href,
    btns,
    dialogs,
    mcpBits,
    localStorage_hits: ls,
    localStorage_total_keys: localStorage.length,
    sessionStorage: ss,
    body_tail: body.slice(-900)
  });
})()
"""


async def main() -> int:
    targets = await cdp_targets(PORT)
    print("TARGETS:")
    for t in targets:
        print(f"  [{t.get('type')}] {t.get('title','')!r} "
              f"{t.get('url','')[:90]}")
    cdp = CdpClient(PORT, timeout=20.0)
    await cdp.attach_chat()
    out = await cdp.evaluate(DUMP_JS)
    await cdp.close()
    data = json.loads(out)
    print("\nTITLE:", data["title"])
    print("URL:", data["url"])
    print("BUTTONS:", data["btns"])
    if data["dialogs"]:
        print("\nDIALOGS:", data["dialogs"])
    print("\nMCP-RELATED LEAF ELEMENTS:")
    for b in data["mcpBits"]:
        print(f"  <{b['tag']}> cls={b['cls']!r} text={b['text']!r}")
    print(f"\nLOCALSTORAGE ({data['localStorage_total_keys']} keys total), "
          "mcp/tool/enable/connector/server hits:")
    for k, v in data["localStorage_hits"].items():
        print(f"  [{k}] = {v}")
    if data["sessionStorage"]:
        print("\nSESSIONSTORAGE:")
        for k, v in data["sessionStorage"].items():
            print(f"  [{k}] = {v}")
    print("\nBODY TAIL:\n", data["body_tail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
