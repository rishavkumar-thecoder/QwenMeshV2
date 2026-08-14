"""Dump cookies from Qwen agent's Cookies database (SQLite)."""
import sqlite3, os, sys, json

profile = sys.argv[1] if len(sys.argv) > 1 else r'C:\Users\RAJEEV KUMAR\QwenAgentC'
cookies_path = os.path.join(profile, 'Network', 'Cookies')

print(f"=== Cookies: {profile} ===\n")

if not os.path.exists(cookies_path):
    print(f"Cookies file not found: {cookies_path}")
    sys.exit(1)

try:
    # Copy to avoid locking issues
    import shutil
    tmp = cookies_path + '.tmp'
    shutil.copy2(cookies_path, tmp)
    
    conn = sqlite3.connect(tmp)
    cursor = conn.cursor()
    
    # Get table structure
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in cursor.fetchall()]
    print(f"Tables: {tables}\n")
    
    # Dump cookies
    cursor.execute("SELECT host_key, name, path, value, is_secure, is_httponly, expires_utc FROM cookies ORDER BY host_key, name")
    rows = cursor.fetchall()
    
    print(f"Total cookies: {len(rows)}\n")
    
    current_host = None
    for host, name, path, value, secure, httponly, expires in rows:
        if host != current_host:
            current_host = host
            print(f"\n--- {host} ---")
        val_preview = value[:50] + "..." if len(value) > 50 else value
        print(f"  {name} = {val_preview}")
        print(f"    path={path}, secure={secure}, httponly={httponly}")
    
    conn.close()
    os.remove(tmp)
    
except Exception as e:
    print(f"Error: {e}")
    if os.path.exists(tmp):
        os.remove(tmp)
