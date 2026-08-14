"""Grep the chat.qwen.ai renderer bundles for the LOCAL_MCP_SERVER /
mcp_client_* handling code. Reveals WHEN and HOW local MCP servers are
connected and pushed to the Electron proxy. Read-only."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

GREP_JS = """
(async () => {
  const srcs = [...document.querySelectorAll("script[src]")]
    .map(s => s.src);
  const needles = ["LOCAL_MCP_SERVER", "mcp_client_connect",
                   "mcp_client_update_config", "mcp_client_tool_list"];
  const hits = [];
  let scanned = 0;
  for (const src of srcs) {
    let text;
    try {
      const r = await fetch(src);
      if (!r.ok) continue;
      text = await r.text();
    } catch (e) { continue; }
    scanned++;
    for (const n of needles) {
      let idx = text.indexOf(n);
      let count = 0;
      while (idx !== -1 && count < 4) {
        hits.push({src: src.split("/").pop().slice(0, 40), needle: n,
                   ctx: text.slice(Math.max(0, idx - 250), idx + 350)
                          .replace(/\\s+/g, " ")});
        idx = text.indexOf(n, idx + n.length);
        count++;
      }
    }
  }
  return JSON.stringify({src_count: srcs.length, scanned, hits});
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=60.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(GREP_JS)
    await cdp.close()
    data = json.loads(raw)
    print(f"scripts: {data['src_count']}, scanned: {data['scanned']}, "
          f"hits: {len(data['hits'])}")
    for h in data["hits"]:
        print(f"\n### {h['src']} :: {h['needle']}")
        print(h["ctx"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
