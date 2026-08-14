"""Run the full Qwen Mesh v2 test suite sequentially.

Usage:  python tests/run_all.py           # deterministic + offline
        python tests/run_all.py --live    # also the live Qwen E2E
Each test runs in its own subprocess with the venv interpreter.
Exit code 0 only if every test passes.
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = [
    "test_mcp_manager.py",
    "test_mesh_bus.py",
    "test_python_agent_e2e.py",
    "test_mission_controller.py",
    "test_qwen_agent_offline.py",
]
# Live tests need agent G launched (qwenmesh.qwen_agent launch).
LIVE_TESTS = [
    "test_qwen_e2e.py",
]


def main() -> int:
    live = "--live" in sys.argv
    tests = TESTS + (LIVE_TESTS if live else [])
    results = []
    for name in tests:
        path = ROOT / "tests" / name
        print(f"\n{'=' * 60}\nRUN  {name}\n{'=' * 60}")
        t0 = time.monotonic()
        stdout = stderr = ""
        try:
            proc = subprocess.run(
                [sys.executable, str(path)], cwd=str(ROOT),
                capture_output=True, text=True, timeout=420)
            rc = proc.returncode
            stdout, stderr = proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            rc = 1
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = "TIMEOUT: test exceeded 420s"
        dur = time.monotonic() - t0
        ok = rc == 0
        results.append((name, ok, dur))
        tail = (stdout or "").strip().splitlines()[-3:]
        for line in tail:
            print("  |", line)
        if not ok:
            print("  STDERR tail:")
            for line in (stderr or "").strip().splitlines()[-8:]:
                print("  !", line)
    print(f"\n{'=' * 60}\nSUMMARY")
    failed = 0
    for name, ok, dur in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  ({dur:.1f}s)")
        failed += 0 if ok else 1
    print(f"{'=' * 60}")
    if failed:
        print(f"{failed}/{len(results)} TESTS FAILED")
        return 1
    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
