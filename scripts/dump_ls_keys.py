"""Dump ALL localStorage keys from Qwen agent's LevelDB."""
import os, re, sys, glob

def extract_ls_keys(path):
    """Extract localStorage keys from LevelDB files."""
    keys = set()
    try:
        with open(path, 'rb') as f:
            data = f.read()
        # LevelDB stores keys as _https://domain\x00key or MAP\x01https://domain\x00key
        # Pattern: _https_chat.qwen.ai\x00 followed by the key
        pattern = rb'_https?://[^\x00]+\x00([^\x00]+)'
        for m in re.finditer(pattern, data):
            try:
                key = m.group(1).decode('utf-8', errors='ignore')
                if key and len(key) < 200:
                    keys.add(key)
            except:
                pass
        # Also look for MAP\x01 prefix (LevelDB map entries)
        pattern2 = rb'MAP\x01[^\x00]+\x00([^\x00]+)'
        for m in re.finditer(pattern2, data):
            try:
                key = m.group(1).decode('utf-8', errors='ignore')
                if key and len(key) < 200:
                    keys.add(key)
            except:
                pass
    except:
        pass
    return keys

profile = sys.argv[1] if len(sys.argv) > 1 else r'C:\Users\RAJEEV KUMAR\QwenAgentC'
ls_dir = os.path.join(profile, 'Local Storage', 'leveldb')

print(f"=== Local Storage Keys: {profile} ===\n")

all_keys = set()
for f in glob.glob(os.path.join(ls_dir, '*')):
    if os.path.isfile(f):
        all_keys.update(extract_ls_keys(f))

print(f"Total unique keys found: {len(all_keys)}\n")
for k in sorted(all_keys):
    print(f"  {k}")
