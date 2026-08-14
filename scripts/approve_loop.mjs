#!/usr/bin/env node
/**
 * QwenMesh V2 - MCP Auto-Approve Loop
 * 
 * Automatically approves MCP tool calls in Qwen Desktop agents.
 * This is a workaround because the approval dialog lives in the
 * server-side web layer (chat.qwen.ai) and cannot be patched out.
 * 
 * Usage: node approve_loop.mjs <port>
 * Example: node approve_loop.mjs 9222
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Configuration
const port = process.argv[2] || "9222";
const debugUrl = `http://127.0.0.1:${port}`;
const pollIntervalMs = 800;
const reconnectDelayMs = 3000;

// Logging
const logDir = path.join(__dirname, "..", "data", "logs");
fs.mkdirSync(logDir, { recursive: true });
const logFile = path.join(logDir, `approve-${port}.log`);

function log(msg) {
  const line = `[${new Date().toISOString()}] ${msg}`;
  console.log(line);
  fs.appendFileSync(logFile, line + "\n");
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

// JavaScript to inject and click "Allow in this chat" button
const CLICK_JS = [
  "(() => {",
  "  const getText = el => (el.getAttribute('aria-label') || el.innerText || el.title || '').trim();",
  "  const buttons = [...document.querySelectorAll('button, [role=button]')];",
  "  let target = buttons.find(el => /allow in this chat/i.test(getText(el)));",
  "  if (!target) {",
  "    const leaf = [...document.querySelectorAll('span, div, button, [role=button]')].find(el => el.children.length === 0 && /allow in this chat/i.test(getText(el)));",
  "    target = leaf ? (leaf.closest('button, [role=button]') || leaf) : null;",
  "  }",
  "  if (target) { target.click(); return 'CLICKED: ' + getText(target); }",
  "  return '';",
  "})()"
].join("\n");

async function watchOnce() {
  const targets = await fetch(`${debugUrl}/json/list`).then(r => r.json());

  const chat = targets.find(t =>
    t.type === "webview" &&
    t.url.includes("chat.qwen.ai")
  );

  if (!chat) {
    throw new Error(`chat webview not found on port ${port}`);
  }

  const ws = new WebSocket(chat.webSocketDebuggerUrl);

  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });

  log(`connected to chat webview on port ${port}`);

  let nextId = 0;
  const pending = new Map();

  ws.addEventListener("message", function(event) {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch {
      return;
    }

    if (!msg.id || !pending.has(msg.id)) return;

    const p = pending.get(msg.id);
    clearTimeout(p.timer);
    pending.delete(msg.id);

    if (msg.error) {
      p.reject(new Error(JSON.stringify(msg.error)));
    } else {
      p.resolve(msg.result);
    }
  });

  ws.addEventListener("close", function() {
    for (const [, p] of pending) {
      clearTimeout(p.timer);
      p.reject(new Error("ws closed"));
    }
    pending.clear();
  });

  function send(method, params) {
    return new Promise((resolve, reject) => {
      const id = ++nextId;

      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error("timeout"));
      }, 5000);

      pending.set(id, { resolve, reject, timer });

      ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async function evaluate(expression) {
    const result = await send("Runtime.evaluate", {
      expression,
      returnByValue: true
    });

    if (result.exceptionDetails) {
      throw new Error("JS error");
    }

    return result.result ? result.result.value : "";
  }

  try {
    while (ws.readyState === 1) {
      try {
        const value = await evaluate(CLICK_JS);

        if (value && value.indexOf("CLICKED") === 0) {
          log(value);
        }
      } catch {
        break;
      }

      await sleep(pollIntervalMs);
    }
  } finally {
    ws.close();
    log(`disconnected from port ${port}`);
  }
}

log(`auto-approve watcher started for port ${port}`);

while (true) {
  try {
    await watchOnce();
  } catch (err) {
    // Retry quietly
  }

  await sleep(reconnectDelayMs);
}
