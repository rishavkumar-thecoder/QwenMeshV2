"""Step 3 pre-check: verify CDP health of pilot agents C, B, D."""
import json, urllib.request, sys

AGENTS = {"C": 9224, "B": 9223, "D": 9225}

def cdp_get(port, path):
    url = f"http://127.0.0.1:{port}{path}"
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode())

ok_all = True
for name, port in AGENTS.items():
    try:
        ver = cdp_get(port, "/json/version")
        targets = cdp_get(port, "/json")
        pages = [t for t in targets if t.get("type") == "page"]
        chat = [t for t in pages if "chat.qwen.ai" in t.get("url", "")]
        print(f"[OK] Agent {name} port={port} browser={ver.get('Browser','?')}")
        print(f"     pages={len(pages)} chat_targets={len(chat)}")
        for t in chat:
            print(f"       -> title={t.get('title','')[:40]!r} url={t.get('url','')[:60]}")
        if not chat:
            ok_all = False
            print(f"[WARN] Agent {name}: no chat.qwen.ai page target!")
    except Exception as e:
        ok_all = False
        print(f"[FAIL] Agent {name} port={port}: {type(e).__name__}: {e}")

print()
print("RESULT:", "ALL HEALTHY - proceed to dispatch" if ok_all else "ISSUES FOUND - fix first")
sys.exit(0 if ok_all else 1)
