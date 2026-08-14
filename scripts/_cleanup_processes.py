"""Check and clean up stale Python processes."""
import subprocess
import psutil

print("Checking for stale Python processes...")
print("=" * 60)

for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'create_time']):
    try:
        if proc.info['name'] and 'python' in proc.info['name'].lower():
            cmdline = ' '.join(proc.info['cmdline'] or [])
            print(f"PID {proc.info['pid']}: {cmdline[:100]}")
            
            # Check if it's related to qwenmesh
            if 'qwenmesh' in cmdline.lower() or 'live_pilot' in cmdline.lower():
                print(f"  -> Found stale qwenmesh process! Killing...")
                proc.kill()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass

print("\nDone.")
