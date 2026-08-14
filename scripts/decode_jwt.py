"""Decode the Qwen JWT token from cookies to understand account structure."""
import sqlite3, os, sys, json, base64, shutil

profile = sys.argv[1] if len(sys.argv) > 1 else r'C:\Users\RAJEEV KUMAR\QwenAgentC'
cookies_path = os.path.join(profile, 'Network', 'Cookies')

tmp = cookies_path + '.tmp2'
shutil.copy2(cookies_path, tmp)

conn = sqlite3.connect(tmp)
cursor = conn.cursor()
cursor.execute("SELECT host_key, name, value FROM cookies WHERE name='token' AND host_key='.qwen.ai'")
row = cursor.fetchone()
conn.close()
os.remove(tmp)

if not row:
    print("No token cookie found.")
    sys.exit(1)

host, name, token = row
print(f"=== Token cookie from {host} ===\n")
print(f"Full token ({len(token)} chars):\n{token}\n")

# Decode JWT (header.payload.signature)
parts = token.split('.')
if len(parts) != 3:
    print("Not a valid JWT format.")
    sys.exit(1)

# Decode header
def b64decode_pad(s):
    s += '=' * (4 - len(s) % 4)
    return base64.urlsafe_b64decode(s)

try:
    header = json.loads(b64decode_pad(parts[0]))
    print(f"[JWT Header] {json.dumps(header, indent=2)}\n")
except Exception as e:
    print(f"Header decode error: {e}")

# Decode payload
try:
    payload = json.loads(b64decode_pad(parts[1]))
    print(f"[JWT Payload] {json.dumps(payload, indent=2)}\n")
    
    # Analyze fields
    print("--- Payload Analysis ---")
    for k, v in payload.items():
        if isinstance(v, str) and len(v) > 100:
            print(f"  {k}: {v[:80]}...")
        elif k in ('iat', 'exp', 'nbf'):
            from datetime import datetime
            try:
                dt = datetime.fromtimestamp(v)
                print(f"  {k}: {v} ({dt.isoformat()})")
            except:
                print(f"  {k}: {v}")
        else:
            print(f"  {k}: {v}")
except Exception as e:
    print(f"Payload decode error: {e}")
