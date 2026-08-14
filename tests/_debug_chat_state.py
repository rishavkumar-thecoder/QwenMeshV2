"""Debug: inspect what Qwen G's chat shows after the E2E attempt."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

DUMP_JS = """
(() => {
  const out = {};
  out.title = document.title;
  out.url = location.href;
  const body = document.body ? document.body.innerText : "";
  out.tail = body.slice(-2500);
  out.buttons = [...document.querySelectorAll("button, [role=button]")]
    .map(b => (b.getAttribute("aria-label") || b.innerText || "").trim())
    .filter(t => t && t.length < 60).slice(0, 40);
  out.allow_like = out.buttons.filter(t => /allow|approve|permit|允许/i.test(t));
  out.has_stop = out.buttons.some(t => /stop|停止/i.test(t));
  return JSON.stringify(out);
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=20.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(DUMP_JS)
    await cdp.close()
    data = json.loads(raw)
    print("title:", data["title"])
    print("url:", data["url"])
    print("buttons:", json.dumps(data["buttons"], ensure_ascii=False))
    print("allow-like:", data["allow_like"], "| generating:", data["has_stop"])
    print("---- chat tail ----")
    print(data["tail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
