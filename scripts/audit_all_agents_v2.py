"""Audit all agents - encoding safe + check IndexedDB for model selection."""
import sqlite3, os, sys, json, base64, shutil, glob, re

def b64decode_pad(s):
    s += '=' * (4 - len(s) % 4)
    return base64.urlsafe_b64decode(s)

def get_token(profile_dir):
    cookies_path = os.path.join(profile_dir, 'Network', 'Cookies')
    if not os.path.exists(cookies_path):
        return None
    tmp = cookies_path + '.check'
    try:
        shutil.copy2(cookies_path, tmp)
        conn = sqlite3.connect(tmp)
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM cookies WHERE name='token' AND host_key='.qwen.ai'")
        row = cursor.fetchone()
        conn.close()
        os.remove(tmp)
        if row:
            return row[0]
    except:
        if os.path.exists(tmp):
            os.remove(tmp)
    return None

def decode_jwt_payload(token):
    parts = token.split('.')
    if len(parts) != 3:
        return None
    try:
        return json.loads(b64decode_pad(parts[1]))
    except:
        return None

def search_idb_for_model(profile_dir):
    """Search IndexedDB for model selection data."""
    idb_dir = os.path.join(profile_dir, 'IndexedDB')
    if not os.path.isdir(idb_dir):
        return []
    
    findings = []
    for root, dirs, files in os.walk(idb_dir):
        for fn in files:
            if fn.endswith('.ldb') or fn.endswith('.log'):
                fp = os.path.join(root, fn)
                try:
                    with open(fp, 'rb') as f:
                        data = f.read()
                    for pat in [rb'qwen-max', rb'qwen-plus', rb'qwen3', rb'qwen-turbo', 
                               rb'modelId', rb'model_id', rb'selectedModel', rb'model_name',
                               rb'thinking', rb'reasoning_effort', rb'qwq']:
                        for m in re.finditer(pat, data, re.IGNORECASE):
                            start = max(0, m.start() - 30)
                            end = min(len(data), m.end() + 80)
                            ctx = data[start:end]
                            printable = re.sub(rb'[^\x20-\x7E]', b'.', ctx).decode('ascii')
                            findings.append(printable[:150])
                except:
                    pass
    return findings

home = r'C:\Users\RAJEEV KUMAR'
agent_dirs = sorted(glob.glob(os.path.join(home, 'QwenAgent*')))

print("=== Multi-Agent Auth Audit ===")
tokens = {}
for ad in agent_dirs:
    name = os.path.basename(ad)
    token = get_token(ad)
    if token:
        payload = decode_jwt_payload(token)
        uid = payload.get('id', 'unknown') if payload else 'INVALID'
        tokens[name] = uid
        print(f"  {name}: user_id={uid[:16]}...")
    else:
        tokens[name] = None
        print(f"  {name}: NO TOKEN")

unique_ids = set(v for v in tokens.values() if v and v != 'INVALID' and v != 'unknown')
print(f"\nUnique accounts: {len(unique_ids)}")

print("\n=== Model Selection in IndexedDB (AgentC) ===")
agent_c = os.path.join(home, 'QwenAgentC')
findings = search_idb_for_model(agent_c)
if findings:
    seen = set()
    for f in findings:
        if f not in seen:
            seen.add(f)
            print(f"  {f}")
else:
    print("  No model-related strings found in IndexedDB")

print("\n=== Model Selection in IndexedDB (AgentB) ===")
agent_b = os.path.join(home, 'QwenAgentB')
findings = search_idb_for_model(agent_b)
if findings:
    seen = set()
    for f in findings:
        if f not in seen:
            seen.add(f)
            print(f"  {f}")
else:
    print("  No model-related strings found in IndexedDB")
