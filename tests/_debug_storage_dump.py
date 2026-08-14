"""Probe v3: full dump of chat.qwen.ai storage state (read-only).

- ALL localStorage keys (values truncated to 400 chars)
- LOCAL_MCP_SERVER full content (pretty printed)
- IndexedDB database names + object store names
- window.electronAPI surface (what IPC the page can call)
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
  const out = {};
  // 1. all localStorage keys
  const ls = {};
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    ls[k] = String(localStorage.getItem(k)).slice(0, 400);
  }
  out.localStorage = ls;
  // 2. LOCAL_MCP_SERVER full
  try {
    out.LOCAL_MCP_SERVER_full = JSON.parse(
      localStorage.getItem("LOCAL_MCP_SERVER") || "null");
  } catch (e) { out.LOCAL_MCP_SERVER_full = String(e); }
  // 3. IndexedDB
  try {
    const dbs = await indexedDB.databases();
    out.idb = [];
    for (const db of dbs) {
      const names = await new Promise((resolve) => {
        const req = indexedDB.open(db.name);
        req.onsuccess = () => {
          const r = req.result;
          const stores = [...r.objectStoreNames];
          r.close();
          resolve(stores);
        };
        req.onerror = () => resolve(["ERR"]);
        req.onblocked = () => resolve(["BLOCKED"]);
      });
      out.idb.push({name: db.name, version: db.version, stores: names});
    }
  } catch (e) { out.idb = String(e); }
  // 4. electronAPI surface
  try {
    out.electronAPI = Object.keys(window.electronAPI || {});
  } catch (e) { out.electronAPI = String(e); }
  return JSON.stringify(out);
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=25.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(DUMP_JS)
    await cdp.close()
    data = json.loads(raw)
    print("=== ALL LOCALSTORAGE KEYS ===")
    for k, v in data["localStorage"].items():
        print(f"\n[{k}]\n{v}")
    print("\n=== LOCAL_MCP_SERVER (full) ===")
    print(json.dumps(data["LOCAL_MCP_SERVER_full"], indent=1,
                     ensure_ascii=False)[:6000])
    print("\n=== INDEXEDDB ===")
    print(json.dumps(data["idb"], indent=1))
    print("\n=== electronAPI keys ===")
    print(data["electronAPI"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
