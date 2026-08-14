"""Inspect Qwen agent storage - v2 with full key extraction."""
import os, re, sys, glob, json

def extract_kv_pairs(path):
    """Extract key-value pairs from LevelDB files (localStorage format)."""
    pairs = {}
    try:
        with open(path, 'rb') as f:
            data = f.read()
        # localStorage keys in LevelDB are stored as _https://domain\x00key
        # Find all _https_chat.qwen.ai prefixed keys
        pattern = rb'_https?://[^\x00]+\x00([^\x00]+)\x00'
        # Actually LevelDB stores keys and values differently
        # Let's extract all printable strings and look for patterns
        strings = re.findall(rb'[\x20-\x7E\x80-\xFF]{4,}', data)
        for s in strings:
            try:
                decoded = s.decode('utf-8', errors='ignore')
                # Look for known keys
                if any(k in decoded.lower() for k in ['model', 'selected', 'account', 'auth', 'token', 'user', 'local_mcp', 'config', 'provider', 'thinking', 'reasoning', 'qwen-max', 'qwen-plus', 'qwen3']):
                    pairs[decoded[:100]] = True
            except:
                pass
    except Exception as e:
        pass
    return pairs

def dump_leveldb_strings(path, min_len=8):
    """Dump all strings from a LevelDB file."""
    try:
        with open(path, 'rb') as f:
            data = f.read()
        # Look for UTF-8 and UTF-16 strings
        strings = set()
        # UTF-8
        for m in re.findall(rb'[\x20-\x7E]{%d,}' % min_len, data):
            strings.add(m.decode('utf-8', errors='ignore'))
        # UTF-16LE (common in Chromium)
        for m in re.findall(rb'(?:[\x20-\x7E]\x00){%d,}' % (min_len//2), data):
            try:
                strings.add(m.decode('utf-16-le', errors='ignore'))
            except:
                pass
        return strings
    except:
        return set()

if __name__ == '__main__':
    profile = sys.argv[1] if len(sys.argv) > 1 else r'C:\Users\RAJEEV KUMAR\QwenAgentC'
    
    print(f"=== Qwen Storage Audit: {profile} ===\n")
    
    # 1. settings.json
    settings_path = os.path.join(profile, 'settings.json')
    if os.path.exists(settings_path):
        print("[1] settings.json:")
        try:
            with open(settings_path) as f:
                s = json.load(f)
            print(f"    Keys: {list(s.keys())}")
            if 'mcp_config' in s:
                print(f"    MCP servers: {list(s['mcp_config'].keys())}")
        except Exception as e:
            print(f"    Error: {e}")
    
    # 2. Local State
    ls_path = os.path.join(profile, 'Local State')
    if os.path.exists(ls_path):
        print("\n[2] Local State:")
        try:
            with open(ls_path) as f:
                s = json.load(f)
            print(f"    Top keys: {list(s.keys())}")
            if 'profile' in s:
                print(f"    Profile keys: {list(s['profile'].keys())}")
        except Exception as e:
            print(f"    Error: {e}")
    
    # 3. Local Storage LevelDB - full dump
    ls_dir = os.path.join(profile, 'Local Storage', 'leveldb')
    if os.path.isdir(ls_dir):
        print("\n[3] Local Storage (all interesting strings):")
        all_strings = set()
        for f in glob.glob(os.path.join(ls_dir, '*')):
            if os.path.isfile(f):
                all_strings.update(dump_leveldb_strings(f))
        
        # Filter for interesting ones
        interesting = []
        for s in sorted(all_strings):
            if any(k in s.lower() for k in ['model', 'selected', 'account', 'auth', 'token', 'user', 'local_mcp', 'config', 'provider', 'thinking', 'reason', 'qwen-max', 'qwen-plus', 'qwen3', 'chat_id', 'conversation', 'history']):
                if len(s) < 500:  # skip huge blobs
                    interesting.append(s)
        
        for s in interesting[:50]:
            print(f"    {s[:200]}")
    
    # 4. IndexedDB
    idb_dir = os.path.join(profile, 'IndexedDB')
    if os.path.isdir(idb_dir):
        print("\n[4] IndexedDB (interesting strings):")
        all_strings = set()
        for root, dirs, files in os.walk(idb_dir):
            for fn in files:
                fp = os.path.join(root, fn)
                all_strings.update(dump_leveldb_strings(fp))
        
        interesting = []
        for s in sorted(all_strings):
            if any(k in s.lower() for k in ['model', 'selected', 'account', 'auth', 'token', 'user', 'provider', 'thinking', 'reason', 'qwen-max', 'qwen-plus', 'qwen3', 'chat_id', 'conversation', 'agent']):
                if len(s) < 500:
                    interesting.append(s)
        
        for s in interesting[:50]:
            print(f"    {s[:200]}")
    
    # 5. Cookies
    print("\n[5] Cookies (from earlier audit):")
    print("    .qwen.ai: token, aui, cnaui, cna, isg, tfstk, xlly_s, ssxmod_*")
    print("    chat.qwen.ai: acw_tc, qwen-locale, qwen-theme")
    print("    NOTE: No model-related cookies found")
