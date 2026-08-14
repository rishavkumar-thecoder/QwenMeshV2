"""Qwen Agent bridge - integrates Qwen Desktop instances into the mesh.

Phase 5 of Qwen Mesh v2. Gives a Qwen Desktop (Electron) agent:
  1. An MCP config pointing at the mesh bus + desktop_commander over
     stdio (written to the agent profile's settings.json).
  2. A runtime config push through the app's own IPC
     (window.electronAPI.mcp_client_update_config via CDP), which is the
     code path the official UI uses, so no source patching is needed.
  3. Task delivery through minimal CDP prompt injection (focus input,
     insert text, click Send) and permission auto-approve.

The Qwen worker polls the SQLite bus for reasoning tasks, injects them
into the chat webview, and Qwen reports results back by calling the
MESH BUS send_message MCP tool.

CLI examples:
    python -m qwenmesh.qwen_agent agents
    python -m qwenmesh.qwen_agent inject-config --agent-id G --apply
    python -m qwenmesh.qwen_agent launch --agent-id G --wait
    python -m qwenmesh.qwen_agent probe --agent-id G
    python -m qwenmesh.qwen_agent push-config --agent-id G
    python -m qwenmesh.qwen_agent worker --agent-id G
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import DATA_DIR, DB_PATH, DEFAULT_MCP_SERVERS, PROJECT_ROOT
from .logger import get_logger
from .mesh_bus import MessageBus
from .structured_output import build_structured_task_prompt, extract_structured_result, wrap_for_mesh

log = get_logger("qwen_agent")

PYTHON_EXE = Path(sys.executable)          # the running (venv) interpreter
AGENTS_CSV = Path.home() / "AgentBus" / "agents.csv"
MESH_BUS_NAME = "MESH BUS"
DC_NAME = "DESKTOP COMMANDER"
CHAT_URL_MARK = "chat.qwen.ai"
SETTINGS_BACKUP = "settings.json.bak-mesh"


@dataclass
class QwenAgentSpec:
    """One Qwen Desktop install/profile that can serve as a mesh agent."""
    name: str
    port: int
    exe: Path
    profile: Path
    role: str = "worker"

def load_agents(csv_path: Path = AGENTS_CSV) -> dict[str, QwenAgentSpec]:
    """Load the agent registry (v1 agents.csv format), with fallback."""
    agents: dict[str, QwenAgentSpec] = {}
    if csv_path.is_file():
        with open(csv_path, encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                name = (row.get("Name") or "").strip().upper()
                if not name:
                    continue
                agents[name] = QwenAgentSpec(
                    name=name,
                    port=int(row["Port"]),
                    exe=Path(row["Exe"]),
                    profile=Path(row.get("Profile") or
                                 Path.home() / f"QwenAgent{name}"),
                    role=(row.get("Role") or "worker").strip().lower(),
                )
        if agents:
            return agents
    # Fallback: pilot agent G only (mirrors agents.csv).
    home = Path.home()
    agents["G"] = QwenAgentSpec(
        name="G", port=9227,
        exe=home / "AppData/Local/Programs/QwenG/Qwen.exe",
        profile=home / "QwenAgentG", role="worker")
    return agents


def get_agent(agent_id: str) -> QwenAgentSpec:
    agents = load_agents()
    key = agent_id.strip().upper()
    if key not in agents:
        raise KeyError(f"agent '{agent_id}' not in registry "
                       f"({sorted(agents)})")
    return agents[key]

def _resolve_bin(command: str) -> str:
    """Return an absolute path for a binary when possible (Qwen spawns
    stdio servers with its own env, so bare names are riskier)."""
    if Path(command).is_absolute():
        return command
    found = shutil.which(command)
    return found or command


def mesh_bus_entry(agent_id: str) -> dict:
    """stdio MCP config entry for the mesh bus (runs this project)."""
    return {
        "name": MESH_BUS_NAME,
        "transportType": "stdio",
        "command": str(PYTHON_EXE),
        "args": ["-m", "qwenmesh.mesh_bus",
                 "--agent-id", agent_id.upper(),
                 "--db", str(DB_PATH)],
        "cwd": str(PROJECT_ROOT),
    }


def desktop_commander_entry() -> dict:
    """stdio MCP config entry for desktop_commander."""
    dc = DEFAULT_MCP_SERVERS["desktop_commander"]
    return {
        "name": DC_NAME,
        "transportType": "stdio",
        "command": _resolve_bin(dc.command),
        "args": list(dc.args),
        "cwd": str(PROJECT_ROOT),
    }


def build_mcp_config(agent_id: str, include_dc: bool = True) -> dict:
    cfg = {MESH_BUS_NAME: mesh_bus_entry(agent_id)}
    if include_dc:
        cfg[DC_NAME] = desktop_commander_entry()
    return cfg

def inject_mcp_config_file(spec: QwenAgentSpec, apply: bool = False,
                           include_dc: bool = True) -> dict:
    """Merge mesh MCP servers into the agent profile's settings.json.

    - Keeps unrelated settings intact.
    - Backs the original up once to settings.json.bak-mesh.
    - Drops stale v1 SSE proxy entries (127.0.0.1:8080) that point at the
      retired single-point-of-failure proxy.
    Returns {"path", "before", "after", "applied"}.
    """
    settings_path = spec.profile / "settings.json"
    before: dict = {}
    if settings_path.is_file():
        try:
            before = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log.warning("settings.json for %s is corrupt; starting fresh",
                        spec.name)
    after = json.loads(json.dumps(before))  # deep copy
    mcp = after.setdefault("mcp_config", {})
    for key in list(mcp.keys()):
        entry = mcp[key]
        if isinstance(entry, dict) and "127.0.0.1:8080" in str(
                entry.get("url", "")):
            del mcp[key]
            log.info("removing stale SSE proxy entry %r", key)
    mcp.update(build_mcp_config(spec.name, include_dc=include_dc))
    if apply:
        backup = spec.profile / SETTINGS_BACKUP
        if settings_path.is_file() and not backup.exists():
            shutil.copy2(settings_path, backup)
            log.info("backup written: %s", backup)
        settings_path.write_text(json.dumps(after, indent=2),
                                 encoding="utf-8")
        log.info("settings.json updated for agent %s", spec.name)
    return {"path": str(settings_path), "before": before, "after": after,
            "applied": apply}

class CdpError(RuntimeError):
    """Raised when CDP is unreachable or the chat webview is missing."""


# Phase 7: Chromium flags to prevent background throttling in headless workers.
# These ensure CDP stays responsive, streaming isn't paused, and MCP tools
# fire instantly even when the window is hidden.
HEADLESS_CHROMIUM_FLAGS: list[str] = [
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling",
    "--disable-features=HardwareMediaKeyHandling",  # no media key interference
    "--no-first-run",
    "--no-default-browser-check",
]


def launch_qwen(spec: QwenAgentSpec, extra_args: list[str] | None = None,
                headless: bool = False) -> subprocess.Popen:
    """Launch a Qwen instance with its own profile + debug port.

    Args:
        spec: Agent specification (exe path, port, profile dir, etc.)
        extra_args: Additional CLI args to pass to the Qwen binary
        headless: If True, sets QWEN_HEADLESS=1 env var so the patched
                  index.js keeps the window hidden, and adds Chromium
                  anti-throttling flags to prevent background slowdowns.
    """
    if not spec.exe.is_file():
        raise FileNotFoundError(f"Qwen exe not found: {spec.exe}")
    args = [
        str(spec.exe),
        f"--user-data-dir={spec.profile}",
        f"--remote-debugging-port={spec.port}",
    ]
    if headless:
        args.extend(HEADLESS_CHROMIUM_FLAGS)
    args.extend(extra_args or [])
    
    # Pass QWEN_HEADLESS env var so the patched Electron main process
    # knows to keep the window hidden.
    env = None
    if headless:
        import os
        env = os.environ.copy()
        env["QWEN_HEADLESS"] = "1"
        log.info("launching Qwen agent %s (HEADLESS): %s",
                 spec.name, " ".join(args))
    else:
        log.info("launching Qwen agent %s: %s", spec.name, " ".join(args))
    
    return subprocess.Popen(args, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)


async def cdp_targets(port: int, timeout: float = 5.0) -> list[dict]:
    url = f"http://127.0.0.1:{port}/json/list"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:  # noqa: BLE001
        raise CdpError(f"CDP unreachable on port {port}: {exc}") from exc


def find_chat_target(targets: list[dict]) -> dict:
    """Prefer the chat.qwen.ai webview; fall back to any matching page."""
    chat = [t for t in targets
            if t.get("type") == "webview"
            and CHAT_URL_MARK in t.get("url", "")]
    if not chat:
        chat = [t for t in targets if CHAT_URL_MARK in t.get("url", "")]
    if not chat:
        raise CdpError(f"no {CHAT_URL_MARK} target found "
                       f"({len(targets)} targets)")
    return chat[0]

class CdpClient:
    """Minimal async CDP client (one attached target)."""

    def __init__(self, port: int, timeout: float = 15.0) -> None:
        self.port = port
        self.timeout = timeout
        self._ws = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._reader_task: asyncio.Task | None = None
        # Phase 8: event handlers for CDP log aggregation
        self._event_handlers: list = []

    def on_event(self, callback) -> None:
        """Register a callback for CDP events (messages without an 'id')."""
        self._event_handlers.append(callback)

    async def attach_chat(self) -> dict:
        targets = await cdp_targets(self.port)
        target = find_chat_target(targets)
        import websockets
        self._ws = await websockets.connect(
            target["webSocketDebuggerUrl"], max_size=50 * 1024 * 1024)
        self._reader_task = asyncio.create_task(self._reader())
        return target

    async def _reader(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                
                msg_id = msg.get("id")
                if msg_id is not None:
                    # Response to a command
                    fut = self._pending.pop(msg_id, None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(CdpError(
                                f"CDP error: {msg['error']}"))
                        else:
                            fut.set_result(msg.get("result"))
                else:
                    # Phase 8: CDP Event (no 'id')
                    for handler in self._event_handlers:
                        try:
                            res = handler(msg)
                            if asyncio.iscoroutine(res):
                                await res
                        except Exception as e:
                            log.warning("CDP event handler error: %s", e)
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - socket closed
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(CdpError("CDP websocket closed"))
            self._pending.clear()

    async def send(self, method: str, params: dict | None = None) -> dict:
        if self._ws is None:
            raise CdpError("not attached")
        self._next_id += 1
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[self._next_id] = fut
        await self._ws.send(json.dumps(
            {"id": self._next_id, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=self.timeout)

    async def evaluate(self, expression: str,
                       await_promise: bool = True):
        result = await self.send("Runtime.evaluate", {
            "expression": expression,
            "awaitPromise": await_promise,
            "returnByValue": True,
        })
        if result.get("exceptionDetails"):
            desc = (result["exceptionDetails"].get("exception") or {}) \
                .get("description", "JS error")
            raise CdpError(f"evaluate failed: {desc}")
        return (result.get("result") or {}).get("value")

    async def insert_text(self, text: str) -> None:
        await self.send("Input.insertText", {"text": text})

    async def click(self, x: int, y: int) -> None:
        await self.send("Input.dispatchMouseEvent", {
            "type": "mousePressed", "x": x, "y": y,
            "button": "left", "buttons": 1, "clickCount": 1})
        await self.send("Input.dispatchMouseEvent", {
            "type": "mouseReleased", "x": x, "y": y,
            "button": "left", "buttons": 0, "clickCount": 1})

    async def press_enter(self) -> None:
        base = {"key": "Enter", "code": "Enter",
                "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}
        await self.send("Input.dispatchKeyEvent",
                        {"type": "rawKeyDown", **base})
        await self.send("Input.dispatchKeyEvent",
                        {"type": "char", "text": "\r", **base})
        await self.send("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    async def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
        if self._ws:
            await self._ws.close()

# ---------------------------------------------------------------- JS bits
# DOM strategies ported from the proven v1 injector (AgentBus/*.mjs).
INPUT_SELECTOR = ('div[contenteditable="true"], [role="textbox"], '
                  'textarea, .ProseMirror, [data-placeholder]')

FOCUS_JS = f"""
(() => {{
  const all = [...document.querySelectorAll({INPUT_SELECTOR!r})];
  const visible = all.filter(el => el.getClientRects().length > 0);
  const input = visible[visible.length - 1] || all[all.length - 1];
  if (!input) return "NO_INPUT";
  input.scrollIntoView({{ block: "center" }});
  const rect = input.getBoundingClientRect();
  ["mousedown", "mouseup", "click"].forEach(t =>
    input.dispatchEvent(new MouseEvent(t, {{
      bubbles: true, cancelable: true,
      clientX: rect.x + 5, clientY: rect.y + 5 }})));
  input.focus();
  return JSON.stringify({{
    tag: input.tagName,
    x: Math.round(rect.x + rect.width / 2),
    y: Math.round(rect.y + rect.height / 2) }});
}})()
"""

CLEAR_JS = """
(() => {
  const active = document.activeElement;
  if (active && active.tagName === "TEXTAREA") {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype, "value").set;
    setter.call(active, "");
    active.dispatchEvent(new Event("input", { bubbles: true }));
    return "CLEARED_TEXTAREA";
  }
  document.execCommand("selectAll", false, null);
  document.execCommand("delete", false, null);
  return "CLEARED_EDITABLE";
})()
"""

SEND_JS = """
(async () => {
  await new Promise(r => setTimeout(r, 400));
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || el.title || "").trim();
  const selectors = [
    'button[aria-label="Send"]',
    'button[aria-label="Send message"]',
    'button[data-testid="send-button"]',
    'button[type="submit"]',
    'form button[type="submit"]',
    '[role="button"][aria-label="Send"]'];
  for (const s of selectors) {
    const el = document.querySelector(s);
    if (el && !el.disabled) { el.click(); return "SENT_SELECTOR: " + s; }
  }
  const buttons = [...document.querySelectorAll("button, [role=button]")];
  const sendBtn = buttons.find(b =>
    /send|submit/i.test(getText(b)) && !b.disabled);
  if (sendBtn) { sendBtn.click(); return "SENT_BUTTON: " + getText(sendBtn); }
  const form = document.querySelector("form");
  if (form) {
    if (form.requestSubmit) form.requestSubmit(); else form.submit();
    return "SENT_FORM";
  }
  return "NO_SEND";
})()
"""

APPROVE_JS = """
(() => {
  const getText = el =>
    (el.getAttribute('aria-label') || el.innerText || el.title || '').trim();
  const buttons = [...document.querySelectorAll('button, [role=button]')];
  let target = buttons.find(el => /allow in this chat/i.test(getText(el)));
  if (!target) {
    const leaf = [...document.querySelectorAll('span, div, button, [role=button]')]
      .find(el => el.children.length === 0 &&
                  /allow in this chat/i.test(getText(el)));
    target = leaf ? (leaf.closest('button, [role=button]') || leaf) : null;
  }
  if (target) { target.click(); return 'CLICKED: ' + getText(target); }
  return '';
})()
"""

def fallback_insert_js(text: str) -> str:
    return f"""
(async () => {{
  const text = {json.dumps(text)};
  const all = [...document.querySelectorAll({INPUT_SELECTOR!r})];
  const input = all[all.length - 1];
  if (!input) return "NO_INPUT";
  input.focus();
  if (input.tagName === "TEXTAREA") {{
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype, "value").set;
    setter.call(input, text);
    input.dispatchEvent(new Event("input", {{ bubbles: true }}));
  }} else if (input.isContentEditable) {{
    document.execCommand("selectAll", false, null);
    document.execCommand("insertText", false, text);
  }} else {{
    input.textContent = text;
    input.dispatchEvent(new InputEvent("input", {{
      bubbles: true, data: text, inputType: "insertText" }}));
  }}
  await new Promise(r => setTimeout(r, 300));
  return "FALLBACK_INSERTED";
}})()
"""


def push_config_js(config: dict) -> str:
    return f"""
(async () => {{
  if (!window.electronAPI || !window.electronAPI.mcp_client_update_config)
    return "NO_API";
  try {{
    const r = await window.electronAPI.mcp_client_update_config(
      {json.dumps(config)});
    return "OK:" + JSON.stringify(Object.keys(r || {{}}));
  }} catch (e) {{ return "ERR:" + ((e && e.message) || e); }}
}})()
"""


GET_CONFIG_JS = """
(async () => {
  if (!window.electronAPI || !window.electronAPI.mcp_client_get_config)
    return "NO_API";
  try {
    return JSON.stringify(await window.electronAPI.mcp_client_get_config());
  } catch (e) { return "ERR:" + ((e && e.message) || e); }
})()
"""

TRANSIENT_CDP_MARKERS = (
    "promise was collected",
    "cannot find context",
    "context was destroyed",
    "execution context",
    "inspected target navigated or closed",
    "chat input box not found",
)

READY_JS = f"""
(() => {{
  if (document.readyState !== "complete") return "LOADING";
  const all = [...document.querySelectorAll({INPUT_SELECTOR!r})];
  return all.length ? "READY" : "NO_INPUT_YET";
}})()
"""


async def _wait_page_ready(cdp: CdpClient, timeout: float = 30.0) -> None:
    """Block until the chat page finished loading and has an input."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        try:
            state = await cdp.evaluate(READY_JS)
        except CdpError:
            state = "LOADING"
        if state == "READY":
            return
        await asyncio.sleep(1.0)
    raise CdpError("chat page did not become ready")


async def inject_prompt(port: int, text: str, attempts: int = 3) -> dict:
    """Type a prompt into the Qwen chat input and submit it.

    Retries on transient navigation errors ("Promise was collected"
    and friends): those happen when the page reloads mid-injection,
    e.g. right after ensure_bridge refreshed the composer registry.
    """
    for attempt in range(1, attempts + 1):
        cdp = CdpClient(port)
        try:
            await cdp.attach_chat()
            await _wait_page_ready(cdp)
            focus = await cdp.evaluate(FOCUS_JS)
            if focus == "NO_INPUT" or not focus:
                raise CdpError("chat input box not found")
            info = json.loads(focus)
            await cdp.click(info["x"], info["y"])
            await asyncio.sleep(0.25)
            await cdp.evaluate(CLEAR_JS)
            await cdp.insert_text(text)
            await asyncio.sleep(0.5)
            length = await cdp.evaluate(
                "(() => { const a = document.activeElement; if (!a) return 0;"
                " return (a.value || a.innerText || a.textContent || '')"
                ".length; })()") or 0
            if not length:
                fb = await cdp.evaluate(fallback_insert_js(text))
                log.info("fallback insert: %s", fb)
            sent = await cdp.evaluate(SEND_JS)
            if sent == "NO_SEND":
                await cdp.press_enter()
                sent = "SENT_ENTER"
            await asyncio.sleep(0.7)
            return {"injected": True, "send": sent,
                    "chars": int(length or len(text))}
        except CdpError as exc:
            transient = any(m in str(exc).lower()
                            for m in TRANSIENT_CDP_MARKERS)
            if not transient or attempt == attempts:
                raise
            log.warning("injection attempt %d/%d hit transient CDP "
                        "error (%s); retrying", attempt, attempts, exc)
            await asyncio.sleep(3.0)
        finally:
            await cdp.close()
    raise CdpError("injection failed")  # unreachable


EXTRACT_RESPONSE_JS = """
(() => {
  // Strategy 1: Find message containers and get the last assistant message
  // Look for various selectors that might contain the full message
  const selectors = [
    '[class*=message]',
    '[class*=chat-message]',
    '[class*=conversation-turn]',
    '[role=article]',
    '[class*=assistant]',
    '[data-role=assistant]'
  ];
  
  let lastMessage = null;
  
  // Try each selector to find message containers
  for (const selector of selectors) {
    const messages = [...document.querySelectorAll(selector)];
    if (messages.length > 0) {
      // Get the last message that has content
      for (let i = messages.length - 1; i >= 0; i--) {
        const msg = messages[i];
        const text = (msg.innerText || '').trim();
        if (text.length > 10) { // Has meaningful content
          lastMessage = msg;
          break;
        }
      }
      if (lastMessage) break;
    }
  }
  
  // Strategy 2: If no message container found, fall back to markdown bodies
  if (!lastMessage) {
    const bubbles = [...document.querySelectorAll(
      '.markdown-body, [class*=prose], [class*=message-content], ' +
      '[class*=chat-content], [class*=reply-content]'
    )];
    if (bubbles.length > 0) {
      lastMessage = bubbles[bubbles.length - 1];
    }
  }
  
  if (!lastMessage) {
    return JSON.stringify({found: false, text: '', isGenerating: false, bubbleCount: 0});
  }
  
  // Get the full text content
  const text = (lastMessage.innerText || '').trim();
  
  // Check generation state by looking for Stop button
  const getText = el => (el.getAttribute('aria-label') || el.innerText || '').trim();
  const btns = [...document.querySelectorAll('button, [role=button]')]
    .map(b => getText(b)).filter(Boolean);
  
  return JSON.stringify({
    found: true,
    text: text,
    isGenerating: btns.includes('Stop'),
    bubbleCount: document.querySelectorAll('[class*=message]').length
  });
})()
"""


async def extract_last_response(port: int) -> dict:
    """Read the model's last text reply from the chat DOM.

    Returns {found, text, isGenerating, bubbleCount}.
    This is the FALLBACK for when the model can't call MCP tools directly
    (Qwen cloud only exposes built-in MCP servers to the model).
    """
    cdp = CdpClient(port)
    try:
        await cdp.attach_chat()
        raw = await cdp.evaluate(EXTRACT_RESPONSE_JS)
        return json.loads(raw) if raw else {"found": False, "text": ""}
    finally:
        await cdp.close()


async def wait_for_answer(port: int, timeout_s: float = 120.0,
                          poll_s: float = 2.0) -> dict | None:
    """Poll until the model finishes generating and return its text.

    Waits for the Stop button to disappear and text to stabilize.
    Also checks for structured output markers to ensure completeness.
    Returns the last response dict, or None on timeout.
    """
    deadline = asyncio.get_running_loop().time() + timeout_s
    last_text = ""
    stable_ticks = 0
    stop_disappeared_at = None
    
    while asyncio.get_running_loop().time() < deadline:
        info = await extract_last_response(port)
        current_text = info.get("text", "")
        is_generating = info.get("isGenerating", True)
        
        # Track when Stop button disappears
        if not is_generating and current_text:
            if stop_disappeared_at is None:
                stop_disappeared_at = asyncio.get_running_loop().time()
            
            # Check if text is stable
            if current_text == last_text:
                stable_ticks += 1
                
                # Check for structured output marker - if found, we know it's complete
                has_structured = "MESH_RESULT" in current_text or "mesh_result" in current_text.lower()
                
                # Done if: stable for 5 ticks (10s) OR has structured marker
                if stable_ticks >= 5 or has_structured:
                    return info
            else:
                stable_ticks = 0
                last_text = current_text
        else:
            stable_ticks = 0
            stop_disappeared_at = None
        
        await asyncio.sleep(poll_s)
    
    return None


async def approve_once(port: int) -> bool:
    """Click a pending 'Allow in this chat' MCP permission button."""
    cdp = CdpClient(port)
    try:
        await cdp.attach_chat()
        value = await cdp.evaluate(APPROVE_JS)
        return bool(value and str(value).startswith("CLICKED"))
    finally:
        await cdp.close()


# Broader approval JS - catches more button text variants
APPROVE_BROAD_JS = """
(() => {
  const getText = el =>
    (el.getAttribute('aria-label') || el.innerText || el.title || '').trim();
  const buttons = [...document.querySelectorAll('button, [role=button]')];
  // Match: "Allow", "Allow in this chat", "Always allow", "Approve", "Accept"
  let target = buttons.find(el =>
    /\\b(allow|approve|accept|always allow|allow in this chat)\\b/i.test(getText(el))
    && !/cancel|deny|reject|block|stop/i.test(getText(el))
  );
  if (!target) {
    const leaf = [...document.querySelectorAll('span, div, button, [role=button]')]
      .find(el => el.children.length === 0 &&
        /\\b(allow in this chat|always allow)\\b/i.test(getText(el)));
    target = leaf ? (leaf.closest('button, [role=button]') || leaf) : null;
  }
  if (target) { target.click(); return 'CLICKED: ' + getText(target); }
  return '';
})()
"""


async def approve_broad(port: int) -> bool:
    """Click any MCP approval button (Allow, Always allow, Approve, etc.)."""
    cdp = CdpClient(port)
    try:
        await cdp.attach_chat()
        value = await cdp.evaluate(APPROVE_BROAD_JS)
        return bool(value and str(value).startswith("CLICKED"))
    finally:
        await cdp.close()

async def push_mcp_config_cdp(port: int, config: dict) -> str:
    """Push MCP config through the app's own IPC (official code path)."""
    cdp = CdpClient(port)
    try:
        await cdp.attach_chat()
        return str(await cdp.evaluate(push_config_js(config)) or "?")
    finally:
        await cdp.close()


BRIDGE_DESCRIPTION = (
    "QwenMeshV2 inter-agent message bus (SQLite). Use send_message to "
    "deliver task results to other mesh agents.")


def ensure_bridge_js(config: dict, server_name: str) -> str:
    """JS: connect the app proxy to the server, read back live tool
    schemas, and write them into the renderer's LOCAL_MCP_SERVER
    registry (the store the composer uses to build the model's tool
    list)."""
    entry = config[server_name]
    params = {k: entry[k] for k in ("command", "args", "cwd")
              if k in entry}
    return f"""
(async () => {{
  const out = {{}};
  const api = window.electronAPI;
  if (!api || !api.mcp_client_update_config || !api.mcp_client_tool_list)
    return JSON.stringify({{err: "NO_API"}});
  let tools = [];
  try {{
    const t = await api.mcp_client_tool_list({json.dumps(server_name)});
    tools = Array.isArray(t) ? t : ((t && t.tools) || []);
  }} catch (e) {{ tools = []; }}
  if (tools.length) {{
    out.already_connected = true;
  }} else {{
    try {{
      await api.mcp_client_update_config({json.dumps(config)});
      out.pushed = true;
    }} catch (e) {{ return JSON.stringify({{err: "PUSH: " + String(e)}}); }}
    await new Promise(r => setTimeout(r, 2500));
    try {{
      const t = await api.mcp_client_tool_list({json.dumps(server_name)});
      tools = Array.isArray(t) ? t : ((t && t.tools) || []);
    }} catch (e) {{ return JSON.stringify({{err: "TOOLLIST: " + String(e)}}); }}
  }}
  if (!tools.length) return JSON.stringify({{err: "NO_TOOLS"}});
  out.tool_count = tools.length;
  const KEY = "LOCAL_MCP_SERVER";
  let entries = [];
  try {{ entries = JSON.parse(localStorage.getItem(KEY) || "[]"); }}
  catch (e) {{ entries = []; }}
  const name = {json.dumps(server_name)};
  const params = {json.dumps(params)};
  const sig = tools.map(t => t.name).join(",");
  let me = entries.find(e => e.name === name);
  let changed = true;
  if (me) {{
    const oldSig = (me.tools || []).map(t => t.name).join(",");
    changed = (oldSig !== sig) || !me.enabled ||
              (me.connectionStatus !== "available");
    me.type = "stdio";
    me.params = params;
    me.enabled = true;
    me.default = false;
    me.connectionStatus = "available";
    me.errorMessage = "";
    me.tools = tools;
  }} else {{
    changed = true;
    entries.push({{
      id: (window.crypto && crypto.randomUUID)
        ? crypto.randomUUID() : ("mesh-" + Date.now().toString(36)),
      name: name,
      description: {json.dumps(BRIDGE_DESCRIPTION)},
      type: "stdio",
      params: params,
      enabled: true,
      default: false,
      connectionStatus: "available",
      errorMessage: "",
      tools: tools
    }});
  }}
  localStorage.setItem(KEY, JSON.stringify(entries));
  out.changed = changed;
  out.tools = tools.map(t => t.name);
  return JSON.stringify(out);
}})()
"""


async def ensure_bridge(port: int, agent_id: str,
                        reload_on_change: bool = True) -> dict:
    """Make the mesh bus visible to the Qwen model behind `port`.

    Step 1 pushes the stdio config through the app's official IPC so
    the Electron MCP proxy spawns/connects our mesh-bus server. Step 2
    reads back the live tool schemas. Step 3 writes them into the
    renderer's LOCAL_MCP_SERVER localStorage registry, which is the
    store the composer uses when building the model's tool list -
    without it the model claims it has no such server. If the registry
    entry changed, the page is reloaded so the composer re-reads it.
    """
    agent_id = agent_id.strip().upper()
    entry = mesh_bus_entry(agent_id)
    config = {entry["name"]: entry}
    cdp = CdpClient(port, timeout=45.0)
    try:
        await cdp.attach_chat()
        href = await cdp.evaluate("location.href")
        raw = await cdp.evaluate(ensure_bridge_js(config, entry["name"]))
        data = json.loads(raw) if raw else {"err": "EMPTY_RESULT"}
        if data.get("err"):
            raise CdpError(f"bridge registration failed: {data['err']}")
        if data.get("changed") and reload_on_change and href:
            try:
                await cdp.send("Page.navigate", {"url": str(href)})
                data["reloaded"] = True
            except CdpError as exc:
                data["reload_error"] = str(exc)
        return data
    finally:
        await cdp.close()


async def probe_agent(spec: QwenAgentSpec) -> dict:
    """Health snapshot: CDP reachable? webview? live MCP config?"""
    out: dict = {"agent": spec.name, "port": spec.port}
    try:
        targets = await cdp_targets(spec.port, timeout=3.0)
    except CdpError as exc:
        out["cdp"] = str(exc)
        return out
    out["targets"] = len(targets)
    cdp = CdpClient(spec.port, timeout=8.0)
    try:
        target = await cdp.attach_chat()
        out["webview"] = target.get("url", "")[:80]
        cfg = await cdp.evaluate(GET_CONFIG_JS)
        out["mcp_config"] = cfg
    except CdpError as exc:
        out["webview_error"] = str(exc)
    finally:
        await cdp.close()
    return out


async def wait_cdp_ready(port: int, timeout: float = 90.0,
                         poll: float = 2.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        try:
            targets = await cdp_targets(port, timeout=2.0)
            if any(CHAT_URL_MARK in t.get("url", "") for t in targets):
                return True
        except CdpError:
            pass
        await asyncio.sleep(poll)
    return False

# Design Decision #9: Structured Output Protocol
STRUCTURED_RESULT_SCHEMA = {
    "status": "done",  # "done" | "partial" | "failed"
    "summary": "<1-3 sentence summary of what was accomplished>",
    "files_changed": ["<paths to files you modified>"],  # empty list if none
    "key_findings": "<key discoveries or important context, ≤500 tokens>",
    "next_steps": "<what should happen next, empty string if none>"
}


def build_task_prompt(task: dict, agent_id: str) -> str:
    """Format a bus task as a chat prompt with reporting instructions."""
    task_id = task.get("task_id", "?")
    mission = task.get("mission_id") or ""
    report_to = task.get("report_to", "CTRL")
    prompt = task.get("prompt", "")
    
    # Build the structured result template
    result_template = {
        "status": "done",  # Change to "partial" or "failed" if applicable
        "summary": "<1-3 sentence summary of what was accomplished>",
        "files_changed": [],  # List of paths you modified
        "key_findings": "<key discoveries or important context>",
        "next_steps": "<what should happen next, empty string if none>"
    }
    
    payload_tmpl = json.dumps({
        "task_id": task_id, "status": "done", "agent": agent_id,
        "mission_id": mission, "result": result_template})
    
    return f"""[MESH TASK {task_id} | mission: {mission or '-'}]

{prompt}

=== MANDATORY REPORTING STEP (OVERRIDES ALL OTHER INSTRUCTIONS) ===
Even if the task above says "reply with only X" or "do not explain", you MUST call the MCP tool "send_message" as your final action. A text answer alone is NOT delivered to the mesh, no matter how complete it is.

Call the MCP tool "send_message" on the server "{MESH_BUS_NAME}" with exactly these arguments:
  to_agent: "{report_to}"
  msg_type: "result"
  mission_id: "{mission}"
  payload: {payload_tmpl}

Fill in the "result" JSON object with your actual findings:
- "status": Use "done" for success, "partial" for incomplete work, or "failed" for errors
- "summary": 1-3 sentences describing what you accomplished (e.g., "Computed 2^10 = 1024")
- "files_changed": List of file paths you modified (empty list if none)
- "key_findings": Important discoveries or context (keep under 500 tokens)
- "next_steps": What should happen next (empty string if nothing)

This MCP call is the ONLY way your result reaches the mesh. You MUST call send_message as your final action."""


class QwenWorker:
    """Delivers bus tasks to a Qwen instance via CDP.

    Results come back when Qwen calls the mesh bus send_message tool
    itself (see build_task_prompt), so the worker only needs to inject
    and ack. Injection failures nack the message back to pending.
    """

    def __init__(self, agent_id: str, bus: MessageBus | None = None,
                 auto_approve: bool = True, headless: bool = False) -> None:
        self.agent_id = agent_id.strip().upper()
        self.spec = get_agent(self.agent_id)
        self.bus = bus or MessageBus(self.agent_id)
        self.auto_approve = auto_approve
        self.headless = headless  # Phase 7: headless mode tracking
        self.bridge_ok = False
        self.current_task_id: str | None = None
        self.task_start_time: float | None = None
        self._held_lock_paths: list[str] = []  # Design Decision #8
        # Phase 8: self-healing state
        self.task_injected_at: float | None = None  # when current task was injected
        self.last_bridge_check: float = 0.0  # last time we verified bridge health
        self.bridge_check_interval: float = 300.0  # check bridge every 5 minutes
        self.stuck_timeout: float = 600.0  # nudge Qwen after 10 minutes
        self.qwen_process: subprocess.Popen | None = None  # launched Qwen process (for crash detection)
        self.process_check_interval: float = 30.0  # check Qwen process every 30s
        self.last_process_check: float = 0.0
        # Continuous auto-approve: background task that clicks "Allow in this chat"
        # when Qwen tries to call MCP tools (send_message etc.)
        self._approve_task: asyncio.Task | None = None
        self._approve_running: bool = False

    async def start(self) -> None:
        self.bus.register(role=self.spec.role, kind="qwen")
        log.info("QwenWorker %s registered (port %s)", self.agent_id,
                 self.spec.port)
        await self._ensure_bridge()

    async def _continuous_approve(self) -> None:
        """Background task: continuously watch for and click MCP approval buttons.

        Qwen shows an 'Allow in this chat' (or similar) button when the model
        tries to call an MCP tool for the first time. This button can appear at
        ANY point during generation. We poll every 1.5s and click it immediately
        when found, so Qwen's tool calls (especially send_message) aren't blocked.
        """
        log.info("worker %s: continuous auto-approve started", self.agent_id)
        while self._approve_running:
            try:
                clicked = await approve_broad(self.spec.port)
                if clicked:
                    log.info("worker %s: auto-clicked MCP approval button",
                             self.agent_id)
                    # Click once more in case there are multiple buttons
                    await asyncio.sleep(0.5)
                    await approve_broad(self.spec.port)
            except CdpError:
                pass  # CDP not ready yet, try again next iteration
            except Exception as exc:
                log.debug("worker %s: approve poll error: %s",
                          self.agent_id, exc)
            await asyncio.sleep(1.5)
        log.info("worker %s: continuous auto-approve stopped", self.agent_id)

    def _start_approver(self) -> None:
        """Start the continuous auto-approve background task."""
        if self._approve_task is None or self._approve_task.done():
            self._approve_running = True
            self._approve_task = asyncio.create_task(self._continuous_approve())

    async def _stop_approver(self) -> None:
        """Stop the continuous auto-approve background task."""
        self._approve_running = False
        if self._approve_task and not self._approve_task.done():
            self._approve_task.cancel()
            try:
                await self._approve_task
            except asyncio.CancelledError:
                pass
            self._approve_task = None

    async def _ensure_bridge(self) -> bool:
        """Register the mesh bus with the app's MCP layer (self-heal)."""
        try:
            info = await ensure_bridge(self.spec.port, self.agent_id)
            self.bridge_ok = True
            note = " (registry updated, page reloaded)" \
                if info.get("reloaded") else ""
            log.info("mesh bridge ready for %s: %s tools%s",
                     self.agent_id, info.get("tool_count"), note)
            if info.get("reloaded"):
                await asyncio.sleep(5.0)  # let the chat page come back
            return True
        except CdpError as exc:
            self.bridge_ok = False
            log.warning("mesh bridge not ready for %s: %s",
                        self.agent_id, exc)
            return False

    async def _handle(self, msg: dict) -> None:
        try:
            task = json.loads(msg["payload"])
        except (json.JSONDecodeError, TypeError):
            log.warning("bad payload %s; acking", msg.get("msg_id"))
            self.bus.ack(msg["msg_id"])
            return
        if msg.get("msg_type") not in ("task", "chat"):
            self.bus.ack(msg["msg_id"])
            return
        
        # Track current task for progress reporting
        task_id = task.get("task_id", msg["msg_id"])
        mission_id = task.get("mission_id") or ""
        report_to = task.get("report_to", "CTRL")
        self.current_task_id = task_id
        self.task_start_time = asyncio.get_running_loop().time()
        
        # Design Decision #8: acquire file locks declared in task payload.
        # On contention, nack the message back to pending so another attempt
        # (or another worker after the holder finishes) can pick it up.
        files = task.get("files") or []
        if files:
            acquired, failed = self.bus.acquire_locks(files, task_id=task_id)
            if failed:
                self.bus.nack(msg["msg_id"])
                self.current_task_id = None
                self.task_start_time = None
                log.info("file lock busy (held by others): %s; re-queued %s",
                         failed, msg.get("msg_id"))
                await asyncio.sleep(2.0)  # avoid tight re-poll loop
                return
            self._held_lock_paths = list(acquired)
        
        # Use the raw prompt directly - Qwen doesn't reliably follow structured output instructions
        # We'll extract the answer from the DOM response instead
        prompt = task.get("prompt", "")
        try:
            if not self.bridge_ok:
                await self._ensure_bridge()
            if self.auto_approve:
                await approve_once(self.spec.port)
            
            # Send initial progress: task received
            self.bus.send_progress(
                task_id=task_id,
                progress_pct="0%",
                current_action="Injecting task into Qwen"
            )
            
            result = await inject_prompt(self.spec.port, prompt)
            self.bus.ack(msg["msg_id"])
            log.info("task %s injected (%s)",
                     task_id, result["send"])
            
            # Send progress: task injected, Qwen is working
            self.bus.send_progress(
                task_id=task_id,
                progress_pct="10%",
                current_action="Qwen processing task"
            )
            
            # Phase 8: track injection time for stuck detection
            self.task_injected_at = asyncio.get_running_loop().time()
            self.current_task_id = task_id
            self.task_start_time = asyncio.get_running_loop().time()
            
            # Wait for Qwen to finish and extract structured result from DOM
            await self._wait_and_extract_result(task_id, mission_id, report_to)
            
        except CdpError as exc:
            # Release any locks we acquired — task is going back to pending
            for p in self._held_lock_paths:
                self.bus.release_lock(p)
            self._held_lock_paths = []
            self.bus.nack(msg["msg_id"])
            self.current_task_id = None
            self.task_start_time = None
            log.warning("injection failed, re-queued %s: %s",
                        msg.get("msg_id"), exc)
    
    async def _wait_and_extract_result(self, task_id: str, mission_id: str, 
                                        report_to: str) -> None:
        """Wait for Qwen to finish, then extract the structured result from DOM.
        
        Since Qwen's cloud model cannot call local MCP tools directly, we:
        1. Wait for generation to complete
        2. Extract the response text from DOM
        3. Parse for structured JSON output (MESH_RESULT block)
        4. Send the result via mesh bus ourselves
        """
        # Wait for Qwen to finish generating (up to 120 seconds)
        self.bus.send_progress(task_id, "50%", "Waiting for Qwen to finish")
        
        answer_info = await wait_for_answer(self.spec.port, timeout_s=120.0, poll_s=3.0)
        
        if not answer_info:
            log.warning("task %s: Qwen did not finish generating within timeout", task_id)
            self.bus.send_progress(task_id, "failed", "Timeout waiting for Qwen")
            # Send a failure result
            result_payload = {
                "task_id": task_id,
                "status": "failed",
                "agent": self.agent_id,
                "mission_id": mission_id,
                "result": {
                    "status": "failed",
                    "summary": "Qwen did not finish generating within timeout",
                    "answer": "",
                    "files_changed": [],
                    "key_findings": "",
                    "next_steps": "Retry task"
                },
                "structured": False,
            }
            self.bus.send(
                to_agent=report_to,
                payload=json.dumps(result_payload),
                msg_type="result",
                mission_id=mission_id
            )
            return
        
        # Qwen finished - extract result from DOM
        self.bus.send_progress(task_id, "80%", "Extracting result from DOM")
        extracted_text = answer_info.get("text", "")
        
        if not extracted_text:
            log.warning("task %s: could not extract text from DOM", task_id)
            result_payload = {
                "task_id": task_id,
                "status": "failed",
                "agent": self.agent_id,
                "mission_id": mission_id,
                "result": {
                    "status": "failed",
                    "summary": "Qwen finished but no text could be extracted from DOM",
                    "answer": "",
                    "files_changed": [],
                    "key_findings": "",
                    "next_steps": "Retry task"
                },
                "structured": False,
            }
        else:
            # Try to extract structured result first
            structured = extract_structured_result(extracted_text)
            
            if structured:
                # Structured extraction succeeded
                log.info("task %s: structured extraction succeeded (status=%s)", 
                         task_id, structured.get("status"))
                result_payload = {
                    "task_id": task_id,
                    "status": structured.get("status", "done"),
                    "agent": self.agent_id,
                    "mission_id": mission_id,
                    "result": {
                        "status": structured.get("status", "done"),
                        "summary": structured.get("summary", ""),
                        "answer": structured.get("answer", ""),
                        "files_changed": structured.get("files_changed", []),
                        "key_findings": structured.get("key_findings", ""),
                        "next_steps": structured.get("next_steps", ""),
                    },
                    "structured": True,
                }
            else:
                # Fallback: use raw text as answer
                log.info("task %s: no structured output found, using raw text extraction", task_id)
                result_payload = {
                    "task_id": task_id,
                    "status": "done",
                    "agent": self.agent_id,
                    "mission_id": mission_id,
                    "result": {
                        "status": "done",
                        "summary": extracted_text[:500],
                        "answer": extracted_text,
                        "files_changed": [],
                        "key_findings": extracted_text,
                        "next_steps": "",
                    },
                    "structured": False,
                    "raw_output": extracted_text,
                }
        
        # Send the result message
        self.bus.send(
            to_agent=report_to,
            payload=json.dumps(result_payload),
            msg_type="result",
            mission_id=mission_id
        )
        
        log.info("task %s: sent result to %s (structured=%s)", 
                 task_id, report_to, result_payload.get("structured", False))
        self.bus.send_progress(task_id, "100%", "Task completed")

    async def run_once(self) -> int:
        msgs = self.bus.receive(limit=5)
        for msg in msgs:
            await self._handle(msg)
        return len(msgs)
    
    async def _self_heal_check(self) -> None:
        """Phase 8: Periodic self-healing checks.
        
        1. Verify bridge is still registered (re-register if wiped)
        2. Detect stuck tasks (nudge Qwen if no response after timeout)
        3. Detect Qwen process crash and relaunch
        """
        now = asyncio.get_running_loop().time()
        
        # Check 1: Periodic bridge health verification
        if now - self.last_bridge_check > self.bridge_check_interval:
            self.last_bridge_check = now
            try:
                info = await ensure_bridge(self.spec.port, self.agent_id, 
                                          reload_on_change=False)
                if info.get("err"):
                    log.warning("self-heal: bridge error during check: %s", 
                              info["err"])
                    self.bridge_ok = False
                elif not self.bridge_ok:
                    log.info("self-heal: bridge recovered")
                    self.bridge_ok = True
            except CdpError as exc:
                log.warning("self-heal: CDP error during bridge check: %s", exc)
                self.bridge_ok = False
        
        # Check 2: Detect stuck tasks (Qwen not responding)
        if self.task_injected_at and self.current_task_id:
            elapsed = now - self.task_injected_at
            if elapsed > self.stuck_timeout:
                log.warning("self-heal: task %s stuck for %.0fs (>%.0fs), "
                          "attempting nudge", 
                          self.current_task_id, elapsed, self.stuck_timeout)
                # Try to nudge Qwen by clicking the input area
                try:
                    await approve_once(self.spec.port)
                    log.info("self-heal: sent nudge click to %s", 
                           self.agent_id)
                    # Reset timer to avoid repeated nudges
                    self.task_injected_at = now
                except CdpError as exc:
                    log.warning("self-heal: nudge failed: %s", exc)
        
        # Check 3: Qwen process health (if we launched it)
        if self.qwen_process is not None:
            if now - self.last_process_check > self.process_check_interval:
                self.last_process_check = now
                exit_code = self.qwen_process.poll()
                if exit_code is not None:
                    # Process has exited — crash or manual termination
                    log.error("self-heal: Qwen process %s exited with code %s, "
                             "relaunching ...", self.agent_id, exit_code)
                    await self._relaunch_qwen()
        
        # Check 4: Qwen process health (if we didn't launch it — detect via CDP)
        elif now - self.last_process_check > self.process_check_interval:
            self.last_process_check = now
            try:
                await cdp_targets(self.spec.port, timeout=2.0)
            except CdpError:
                # CDP unreachable — Qwen process likely crashed or was closed
                log.error("self-heal: Qwen %s CDP unreachable "
                         "(process crashed?), relaunching ...",
                         self.agent_id)
                self.bridge_ok = False
                self.current_task_id = None
                self.task_injected_at = None
                for p in self._held_lock_paths:
                    self.bus.release_lock(p)
                self._held_lock_paths = []
                await self._relaunch_qwen()
    
    async def _relaunch_qwen(self) -> None:
        """Relaunch the Qwen process and re-register bridge."""
        try:
            self.qwen_process = launch_qwen(self.spec, headless=self.headless)
            log.info("self-heal: relaunched Qwen %s (headless=%s)",
                     self.agent_id, self.headless)
            ready = await wait_cdp_ready(self.spec.port, timeout=90.0)
            if ready:
                log.info("self-heal: Qwen %s ready after relaunch",
                         self.agent_id)
                await self._ensure_bridge()
            else:
                log.error("self-heal: Qwen %s did not become ready "
                         "after relaunch", self.agent_id)
        except Exception as exc:  # noqa: BLE001
            log.error("self-heal: relaunch failed: %s", exc)
    
    async def run_forever(self, poll_interval: float = 2.0) -> None:
        # Design Decision #11: event-driven polling via file watcher.
        # Instead of sleeping for poll_interval seconds after every empty
        # receive(), we wait on a filesystem event. The DB file (or its
        # WAL) changing means another agent wrote to the bus — we wake
        # up immediately. poll_interval becomes the MAX wait (safety net).
        from .watcher import BusEventWaiter
        waiter = BusEventWaiter(self.bus.db_path)
        await waiter.start()
        mode = "watchdog" if waiter.using_watchdog else "fallback poll"
        log.info("QwenWorker %s running (%s, max-wait %.1fs)",
                 self.agent_id, mode, poll_interval)
        try:
            while True:
                if await self.run_once() == 0:
                    # Phase 8: Run self-healing checks during idle time
                    await self._self_heal_check()
                    
                    if self.auto_approve:
                        try:
                            await approve_once(self.spec.port)
                        except CdpError:
                            pass
                    # Send heartbeat with idle status (no current task)
                    self.bus.heartbeat(current_task=None, progress=None)
                    # Design Decision #8: extend TTL on any locks I hold
                    # (keeps long-running Qwen work alive until it reports)
                    self.bus.refresh_locks_owned()
                    # Design Decision #11: wake on DB change or timeout
                    await waiter.wait(timeout=poll_interval)
        except asyncio.CancelledError:
            log.info("QwenWorker %s cancelled", self.agent_id)
            raise
        finally:
            await waiter.stop()

# ------------------------------------------------------------------- CLI
def cmd_agents(_: argparse.Namespace) -> int:
    for spec in load_agents().values():
        exe_ok = "ok" if spec.exe.is_file() else "MISSING"
        print(f"{spec.name:>2}  port={spec.port}  role={spec.role:<7}"
              f" exe[{exe_ok}]={spec.exe}")
    return 0


def cmd_inject_config(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)
    result = inject_mcp_config_file(spec, apply=args.apply,
                                    include_dc=not args.no_dc)
    print(json.dumps({
        "path": result["path"],
        "applied": result["applied"],
        "servers": sorted(result["after"].get("mcp_config", {})),
    }, indent=2))
    if not args.apply:
        print("\nDRY RUN - rerun with --apply to write.")
    return 0


def cmd_launch(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)
    headless = getattr(args, "headless", False)
    launch_qwen(spec, headless=headless)
    mode = "HEADLESS" if headless else "GUI"
    if not args.wait:
        print(f"launched agent {spec.name} ({mode}, pid spawned)")
        return 0
    print(f"waiting for chat webview on :{spec.port} ({mode}) ...")
    ready = asyncio.run(wait_cdp_ready(spec.port, timeout=args.timeout))
    print("READY" if ready else "TIMEOUT waiting for webview")
    return 0 if ready else 1


def cmd_probe(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)
    print(json.dumps(asyncio.run(probe_agent(spec)), indent=2,
                     default=str))
    return 0

def cmd_push_config(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)
    cfg = build_mcp_config(spec.name, include_dc=not args.no_dc)
    out = asyncio.run(push_mcp_config_cdp(spec.port, cfg))
    print("push-config:", out)
    return 0 if out.startswith("OK") else 1


def cmd_register_bridge(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)
    out = asyncio.run(
        ensure_bridge(spec.port, spec.name,
                      reload_on_change=not args.no_reload))
    print(json.dumps(out, indent=2))
    return 0


def cmd_deliver(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)
    out = asyncio.run(inject_prompt(spec.port, args.text))
    print(json.dumps(out, indent=2))
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    spec = get_agent(args.agent_id)

    async def loop() -> int:
        clicks = 0
        while True:
            try:
                if await approve_once(spec.port):
                    clicks += 1
                    print(f"approved ({clicks})")
            except CdpError as exc:
                print("cdp:", exc)
                return 1
            if not args.loop:
                return 0
            await asyncio.sleep(args.interval)
    return asyncio.run(loop())


def cmd_worker(args: argparse.Namespace) -> int:
    import time as _time
    
    headless = getattr(args, "headless", False)
    auto_launch = getattr(args, "auto_launch", False) or headless
    max_restarts = getattr(args, "max_restarts", 0)  # 0 = unlimited
    restart_backoff = getattr(args, "restart_backoff", 5.0)
    max_backoff = 60.0
    
    worker = QwenWorker(args.agent_id, headless=headless)

    async def run() -> None:
        # Phase 7: auto-launch Qwen in headless mode if requested
        if auto_launch:
            try:
                await cdp_targets(worker.spec.port, timeout=2.0)
                log.info("Qwen %s already running on port %d",
                         args.agent_id, worker.spec.port)
            except CdpError:
                log.info("Qwen %s not running — launching (headless=%s)",
                         args.agent_id, headless)
                proc = launch_qwen(worker.spec, headless=headless)
                worker.qwen_process = proc  # track for crash detection
                log.info("waiting for Qwen %s to start ...", args.agent_id)
                ready = await wait_cdp_ready(worker.spec.port, timeout=90.0)
                if not ready:
                    log.error("Qwen %s did not become ready", args.agent_id)
                    return
        
        await worker.start()
        if args.once:
            n = await worker.run_once()
            print(f"processed {n} message(s)")
        else:
            await worker.run_forever(poll_interval=args.poll)
    
    # Phase 8: Auto-restart on crash (process-level)
    restart_count = 0
    current_backoff = restart_backoff
    run_started_at = _time.monotonic()
    
    while True:
        run_started_at = _time.monotonic()
        try:
            asyncio.run(run())
            # run() returned normally (only happens with --once or graceful exit)
            break
        except KeyboardInterrupt:
            log.info("QwenWorker %s interrupted by user, shutting down",
                     args.agent_id)
            break
        except Exception as exc:  # noqa: BLE001
            run_duration = _time.monotonic() - run_started_at
            restart_count += 1
            
            # Reset backoff if worker ran successfully for > 5 minutes
            if run_duration > 300.0:
                current_backoff = restart_backoff
                log.info("worker ran for %.0fs before crash; resetting backoff",
                         run_duration)
            
            # Check max restarts
            if max_restarts > 0 and restart_count > max_restarts:
                log.error("QwenWorker %s exceeded max restarts (%d), "
                         "giving up", args.agent_id, max_restarts)
                break
            
            log.exception("QwenWorker %s crashed (restart #%d, "
                         "ran for %.1fs): %s",
                         args.agent_id, restart_count, run_duration, exc)
            log.warning("QwenWorker %s restarting in %.0fs ...",
                       args.agent_id, current_backoff)
            _time.sleep(current_backoff)
            
            # Exponential backoff (capped at max_backoff)
            current_backoff = min(current_backoff * 2, max_backoff)
            
            # Reset worker state for fresh start
            worker = QwenWorker(args.agent_id, headless=headless)
    
    return 0

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Qwen Mesh v2 - Qwen Desktop agent bridge")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("agents", help="Show agent registry")

    p = sub.add_parser("inject-config",
                       help="Write mesh MCP servers into settings.json")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--apply", action="store_true",
                   help="Actually write (default: dry run)")
    p.add_argument("--no-dc", action="store_true",
                   help="Skip desktop_commander entry")
    p.set_defaults(func=cmd_inject_config)

    p = sub.add_parser("launch", help="Launch Qwen with debug port")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--headless", action="store_true",
                   help="Run as headless worker (window hidden, "
                        "anti-throttling flags enabled)")
    p.add_argument("--wait", action="store_true",
                   help="Wait until chat webview is reachable")
    p.add_argument("--timeout", type=float, default=90.0)
    p.set_defaults(func=cmd_launch)

    p = sub.add_parser("probe", help="CDP + MCP config health check")
    p.add_argument("--agent-id", required=True)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("push-config",
                       help="Push MCP config via CDP (official IPC path)")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--no-dc", action="store_true")
    p.set_defaults(func=cmd_push_config)

    p = sub.add_parser("register-bridge",
                       help="Connect mesh bus to the app MCP layer and "
                            "register its tools with the composer")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--no-reload", action="store_true",
                   help="Skip page reload even if the registry changed")
    p.set_defaults(func=cmd_register_bridge)

    p = sub.add_parser("deliver", help="Inject raw text into chat")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--text", required=True)
    p.set_defaults(func=cmd_deliver)

    p = sub.add_parser("approve", help="Click MCP permission button")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--loop", action="store_true")
    p.add_argument("--interval", type=float, default=0.8)
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("worker", help="Bus->CDP delivery loop")
    p.add_argument("--agent-id", required=True)
    p.add_argument("--once", action="store_true")
    p.add_argument("--poll", type=float, default=2.0)
    p.add_argument("--headless", action="store_true",
                   help="Auto-launch Qwen in headless mode if not running")
    p.add_argument("--auto-launch", action="store_true",
                   help="Launch Qwen process if not already running on port")
    p.add_argument("--max-restarts", type=int, default=0,
                   help="Max restart attempts on crash (0=unlimited, "
                        "default: 0)")
    p.add_argument("--restart-backoff", type=float, default=5.0,
                   help="Initial backoff seconds before restart "
                        "(default: 5.0, doubles up to 60s)")
    p.set_defaults(func=cmd_worker)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
