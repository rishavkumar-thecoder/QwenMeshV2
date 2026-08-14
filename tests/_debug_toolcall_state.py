"""Why is the send_message tool call stuck? Dump tool-call chips,
permission prompts, generation state, and the FULL LOCAL_MCP_SERVER
registry (name/enabled/status/tool-count per entry).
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
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(Boolean);
  const interesting = btns.filter(t =>
    /stop|send|allow|approve|regenerate|continue|confirm|cancel/i.test(t));
  const body = document.body ? document.body.innerText : "";
  // tool-call chips
  const chips = [...document.querySelectorAll(
      "[class*=tool], [class*=Tool], [class*=mcp], [class*=Mcp]")]
    .filter(el => (el.innerText || "").length > 0 &&
                  (el.innerText || "").length < 300)
    .slice(-12)
    .map(el => ({cls: String(el.className).slice(0, 90),
                 text: el.innerText.replace(/\\s+/g, " ").slice(0, 160)}));
  // permission-ish text anywhere
  const perm = [...document.querySelectorAll("*")]
    .filter(el => el.children.length === 0 &&
      /allow|permission|approve this|do you want/i.test(el.innerText || ""))
    .slice(0, 10)
    .map(el => (el.innerText || "").slice(0, 140));
  let registry = "PARSE_FAIL";
  try {
    const raw = JSON.parse(localStorage.getItem("LOCAL_MCP_SERVER") || "[]");
    registry = raw.map(e => ({
      name: e.name, enabled: e.enabled, status: e.connectionStatus,
      err: e.errorMessage || "", toolCount: (e.tools || []).length,
      tools: (e.tools || []).slice(0, 8).map(t => t.name)}));
  } catch (e) { registry = "ERR " + String(e); }
  return JSON.stringify({interesting, chips, perm, registry,
                         tail: body.slice(-500)}, null, 1);
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=20.0)
    await cdp.attach_chat()
    out = await cdp.evaluate(DUMP_JS)
    await cdp.close()
    data = json.loads(out)
    print("INTERESTING BUTTONS:", data["interesting"])
    print("\nTOOL/MCP CHIPS:")
    for c in data["chips"]:
        print(f"  cls={c['cls']!r}\n    text={c['text']!r}")
    print("\nPERMISSION-ISH TEXT:", data["perm"] or "(none)")
    print("\nLOCAL_MCP_SERVER REGISTRY:")
    print(json.dumps(data["registry"], indent=1))
    print("\nBODY TAIL:\n", data["tail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
