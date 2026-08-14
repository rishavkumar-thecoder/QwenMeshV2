"""Debug 7: dump the full current view (after MCP menu click)."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

DUMP_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button], a")]
    .map(b => getText(b)).filter(t => t && t.length < 70);
  return JSON.stringify({
    url: location.href,
    title: document.title,
    body: (document.body ? document.body.innerText : "").slice(0, 3500),
    buttons: [...new Set(btns)].slice(0, 60)
  });
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=25.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(DUMP_JS)
    await cdp.close()
    data = json.loads(raw)
    print("url:", data["url"], "| title:", data["title"])
    print("buttons:", data["buttons"])
    print("---- body ----")
    print(data["body"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
