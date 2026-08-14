"""Check all Qwen agent profiles for auth tokens and model preferences."""
import sqlite3, os, sys, json, base64, shutil, glob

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

def get_ls_keys(profile_dir):
    """Get localStorage keys from LevelDB."""
    import re
    ls_dir = os.path.join(profile_dir, 'Local Storage', 'leveldb')
    if not os.path.isdir(ls_dir):
        return []
    keys = set()
    for f in glob.glob(os.path.join(ls_dir, '*')):
        if os.path.isfile(f):
            try:
                with open(f, 'rb') as fh:
                    data = fh.read()
                for m in re.finditer(rb'_https?://[^\x00]+\x00([^\x00]+)', data):
                    try:
                        key = m.group(1).decode('utf-8', errors='ignore')
                        if key and len(key) < 200:
                            keys.add(key)
                    except:
                        pass
            except:
                pass
    return sorted(keys)

# Find all Qwen agent directories
home = r'C:\Users\RAJEEV KUMAR'
agent_dirs = sorted(glob.glob(os.path.join(home, 'QwenAgent*')))

print("=== Multi-Agent Auth & Storage Audit ===\n")
print(f"Found {len(agent_dirs)} agent profiles\n")

tokens = {}
for ad in agent_dirs:
    name = os.path.basename(ad)
    token = get_token(ad)
    ls_keys = get_ls_keys(ad)
    
    print(f"--- {name} ---")
    if token:
        payload = decode_jwt_payload(token)
        if payload:
            user_id = payload.get('id', 'unknown')
            tokens[name] = user_id
            print(f"  Token: YES (user_id: {user_id[:20]}...)")
            print(f"  Expires: {payload.get('exp', 'N/A')}")
        else:
            print(f"  Token: YES (invalid JWT)")
            tokens[name] = 'INVALID'
    else:
        print(f"  Token: NO (not logged in)")
        tokens[name] = None
    
    # Check for model-related keys
    model_keys = [k for k in ls_keys if any(x in k.lower() for x in ['model', 'selected', 'provider', 'thinking', 'reason'])]
    mcp_keys = [k for k in ls_keys if 'mcp' in k.lower()]
    other_keys = [k for k in ls_keys if k not in model_keys and k not in mcp_keys and len(k) < 100]
    
    print(f"  localStorage keys: {len(ls_keys)} total")
    if model_keys:
        print(f"    Model-related: {model_keys}")
    if mcp_keys:
        print(f"    MCP-related: {mcp_keys}")
    if other_keys:
        print(f"    Other: {[k[:60] for k in other_keys[:10]]}")
    print()

# Summary
print("\n=== SUMMARY ===")
unique_ids = set(v for v in tokens.values() if v and v != 'INVALID')
print(f"Unique accounts across {len(agent_dirs)} agents: {len(unique_ids)}")
if len(unique_ids) == 1:
    print("  -> All agents share the SAME account (same user_id)")
elif len(unique_ids) > 1:
    print(f"  -> {len(unique_ids)} different accounts detected:")
    for uid in unique_ids:
        agents = [k for k, v in tokens.items() if v == uid]
        print(f"     {uid[:20]}... used by: {agents}")
else:
    print("  -> No valid tokens found")
