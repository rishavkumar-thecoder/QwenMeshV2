"""Inspect Qwen agent's localStorage and IndexedDB for model selection data."""
import os, re, sys, glob

def extract_strings(path, min_len=4):
    """Extract printable strings from a binary file."""
    try:
        with open(path, 'rb') as f:
            data = f.read()
        # Extract UTF-8 strings
        pattern = rb'[\x20-\x7E]{%d,}' % min_len
        return [m.decode('utf-8', errors='ignore') for m in re.findall(pattern, data)]
    except:
        return []

def search_storage(profile_dir, patterns):
    """Search LevelDB files for matching strings."""
    results = {}
    
    # Search Local Storage
    ls_dir = os.path.join(profile_dir, 'Local Storage', 'leveldb')
    if os.path.isdir(ls_dir):
        for f in glob.glob(os.path.join(ls_dir, '*.ldb')) + glob.glob(os.path.join(ls_dir, '*.log')):
            strings = extract_strings(f)
            for s in strings:
                for pat in patterns:
                    if re.search(pat, s, re.IGNORECASE):
                        fname = os.path.basename(f)
                        if fname not in results:
                            results[fname] = []
                        results[fname].append(s[:200])
    
    # Search IndexedDB
    idb_dir = os.path.join(profile_dir, 'IndexedDB')
    if os.path.isdir(idb_dir):
        for root, dirs, files in os.walk(idb_dir):
            for fn in files:
                if fn.endswith('.ldb') or fn.endswith('.log'):
                    fp = os.path.join(root, fn)
                    strings = extract_strings(fp)
                    for s in strings:
                        for pat in patterns:
                            if re.search(pat, s, re.IGNORECASE):
                                fname = f"IDB/{fn}"
                                if fname not in results:
                                    results[fname] = []
                                results[fname].append(s[:200])
    
    return results

if __name__ == '__main__':
    profile = sys.argv[1] if len(sys.argv) > 1 else r'C:\Users\RAJEEV KUMAR\QwenAgentC'
    
    patterns = [
        r'model',
        r'qwen[-_]?(max|plus|turbo|3\.?7|3\.?8)',
        r'selected',
        r'provider',
        r'thinking',
        r'reason',
        r'LOCAL_MCP',
        r'auth',
        r'token',
        r'user[-_]?id',
        r'account',
    ]
    
    print(f"=== Inspecting: {profile} ===\n")
    results = search_storage(profile, patterns)
    
    if not results:
        print("No matches found.")
    else:
        for fname, matches in sorted(results.items()):
            print(f"\n[FILE] {fname} ({len(matches)} matches):")
            # Deduplicate and print
            seen = set()
            for m in matches:
                if m not in seen:
                    seen.add(m)
                    print(f"   {m[:150]}")
