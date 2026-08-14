"""Minimal CDP sanity check using websockets (async): attach to chat webview, evaluate 1+1."""
import asyncio
import json
from urllib.request import urlopen
import websockets

PORT = 9224

async def main():
    targets = json.loads(urlopen(f"http://127.0.0.1:{PORT}/json", timeout=5).read().decode())
    chat = next((t for t in targets if t.get('type') == 'webview' and 'chat.qwen.ai' in t.get('url', '')), None)
    if not chat:
        print("FAIL: no chat.qwen.ai webview target")
        return
    
    ws_url = chat.get('webSocketDebuggerUrl')
    print(f"Attaching to webview: {ws_url[:80]}...")
    
    async with websockets.connect(ws_url, max_size=50*1024*1024) as ws:
        req = {"id": 1, "method": "Runtime.evaluate",
               "params": {"expression": "1 + 1", "returnByValue": True}}
        await ws.send(json.dumps(req))
        resp = json.loads(await ws.recv())
    
    result = resp.get('result', {}).get('result', {})
    print(f"Runtime.evaluate response: {result}")
    if result.get('value') == 2:
        print("CDP INJECTION WORKS")
    else:
        print(f"UNEXPECTED: {resp}")

asyncio.run(main())
