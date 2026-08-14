"""Live test: can Qwen G execute a simple MCP tool call on command?

Stops any stuck generation, injects a natural-language tool request,
then watches for the tool call + resulting bus message.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.mesh_bus import MessageBus  # noqa: E402
from qwenmesh.qwen_agent import (  # noqa: E402
    CdpClient, approve_once, inject_prompt)

PORT = 9227
WATCHER = "LEADG"

STOP_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const stop = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Stop");
  if (!stop) return "NO_STOP";
  stop.click();
  return "STOPPED";
})()
"""

STATE_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(Boolean);
  const body = document.body ? document.body.innerText : "";
  return JSON.stringify({
    generating: btns.includes("Stop"),
    battle: btns.includes("I prefer this response"),
    mentions_tool: /send_message|MESH BUS/i.test(body),
    tail: body.slice(-400)
  });
})()
"""

PROMPT = (
    "Please use the MCP server named \"MESH BUS\": call its tool "
    "send_message with to_agent=\"LEADG\", msg_type=\"chat\", and "
    "payload=\"mesh bridge works\". After calling the tool, tell me "
    "what happened.")


async def main() -> int:
    bus = MessageBus(WATCHER)
    bus.register(role="leader", kind="controller")
    for m in bus.receive(limit=50):
        bus.ack(m["msg_id"])

    cdp = CdpClient(PORT, timeout=15.0)
    await cdp.attach_chat()
    print("stop:", await cdp.evaluate(STOP_JS))
    await cdp.close()
    await asyncio.sleep(2.0)

    print("inject:", await inject_prompt(PORT, PROMPT))

    deadline = asyncio.get_running_loop().time() + 150
    last_log = 0.0
    while asyncio.get_running_loop().time() < deadline:
        try:
            await approve_once(PORT)
        except Exception:  # noqa: BLE001
            pass
        cdp = CdpClient(PORT, timeout=12.0)
        try:
            await cdp.attach_chat()
            state = json.loads(await cdp.evaluate(STATE_JS))
            if state["battle"]:
                await cdp.evaluate(
                    "(() => { const getText = el => (el.getAttribute("
                    "'aria-label') || el.innerText || '').trim();"
                    " const b = [...document.querySelectorAll("
                    "'button,[role=button]')].find(x => getText(x) ==="
                    " 'I prefer this response'); if (b) b.click();"
                    " return 1; })()")
                print("[OK] resolved battle mode")
        except Exception as exc:  # noqa: BLE001
            print("state probe err:", exc)
        finally:
            await cdp.close()

        got = bus.receive(limit=10)
        for m in got:
            print("BUS MESSAGE:", m["msg_type"], m["payload"][:200])
            bus.ack(m["msg_id"])
        if got:
            print("\nSIMPLE TOOL CALL TEST: PASS (result on bus)")
            return 0

        now = asyncio.get_running_loop().time()
        if now - last_log > 15:
            last_log = now
            print(f"  ... generating={state.get('generating')} "
                  f"mentions_tool={state.get('mentions_tool')} "
                  f"tail={state.get('tail', '')[-120:]!r}")
        await asyncio.sleep(3.0)

    print("\nSIMPLE TOOL CALL TEST: TIMEOUT")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
