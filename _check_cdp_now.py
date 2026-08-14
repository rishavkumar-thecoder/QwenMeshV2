"""Quick CDP probe - check what's running on each agent port."""
import httpx
import json
import sys

PORTS = {
    "A": 9222,
    "B": 9223,
    "C": 9224,
    "D": 9225,
    "F": 9226,
    "G": 9227,
}

for agent, port in PORTS.items():
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/json/list", timeout=3)
        targets = r.json()
        print(f"\n{'='*60}")
        print(f"Agent {agent} (port {port}): {len(targets)} target(s)")
        for t in targets[:5]:
            t_type = t.get("type", "?")
            t_url = t.get("url", "?")
            t_title = t.get("title", "")
            print(f"  [{t_type}] {t_url[:90]}")
            if t_title:
                print(f"         title: {t_title[:60]}")
        
        # Find the chat webview and check its MCP state
        chat_targets = [t for t in targets if "chat.qwen.ai" in t.get("url", "")]
        if chat_targets:
            print(f"\n  ** Chat target found!")
    except Exception as e:
        print(f"\nAgent {agent} (port {port}): OFFLINE ({e})")

# Also check what localStorage keys exist for MCP
print("\n" + "="*60)
print("Checking LOCAL_MCP_SERVER in localStorage...")
print("="*60)

import asyncio
import websockets

async def check_ls(port, agent):
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/json/list", timeout=3)
        targets = r.json()
        chat = [t for t in targets if "chat.qwen.ai" in t.get("url", "") and t.get("type") == "webview"]
        if not chat:
            chat = [t for t in targets if "chat.qwen.ai" in t.get("url", "")]
        if not chat:
            print(f"  Agent {agent}: No chat webview found")
            return
        
        ws_url = chat[0]["webSocketDebuggerUrl"]
        async with websockets.connect(ws_url, max_size=50*1024*1024) as ws:
            # Get MCP config
            msg = json.dumps({
                "id": 1,
                "method": "Runtime.evaluate",
                "params": {
                    "expression": """
                    (async () => {
                        const KEY = 'LOCAL_MCP_SERVER';
                        const raw = localStorage.getItem(KEY);
                        if (!raw) return JSON.stringify({error: 'no LOCAL_MCP_SERVER key'});
                        const entries = JSON.parse(raw);
                        const out = entries.map(e => ({
                            name: e.name,
                            enabled: e.enabled,
                            status: e.connectionStatus,
                            tools: (e.tools || []).map(t => t.name),
                            toolCount: (e.tools || []).length
                        }));
                        return JSON.stringify(out);
                    })()
                    """,
                    "awaitPromise": True,
                    "returnByValue": True
                }
            })
            await ws.send(msg)
            resp = json.loads(await ws.recv())
            result = resp.get("result", {}).get("result", {}).get("value", "")
            if result:
                data = json.loads(result)
                print(f"\n  Agent {agent}: LOCAL_MCP_SERVER contents:")
                for entry in data:
                    print(f"    - {entry['name']}: enabled={entry['enabled']}, "
                          f"status={entry['status']}, tools={entry['tools']}")
            else:
                err = resp.get("result", {}).get("exceptionDetails", {})
                print(f"  Agent {agent}: Error - {err}")
    except Exception as e:
        print(f"  Agent {agent}: {e}")

async def main():
    for agent, port in PORTS.items():
        await check_ls(port, agent)

asyncio.run(main())
