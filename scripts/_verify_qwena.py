import sys
from pathlib import Path
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.qwen_agent import load_agents

specs = load_agents()
print(f"Loaded {len(specs)} agents from registry:\n")
for name in ("A", "B", "C", "D", "F", "G"):
    s = specs.get(name)
    if s is None:
        print(f"  {name}: MISSING")
        continue
    exists = s.exe.is_file()
    marker = "OK" if exists else "EXE NOT FOUND"
    print(f"  {name}  port={s.port}  role={s.role:6s}  exe={s.exe}  [{marker}]")

a = specs.get("A")
print()
if a and "QwenA" in str(a.exe):
    print("[PASS] Agent A now points to dedicated Programs\\QwenA\\Qwen.exe (no longer shares the base install).")
else:
    print("[FAIL] Agent A still points at:", a.exe if a else "MISSING")
