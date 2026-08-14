"""Test file locking with TTL (Design Decision #8)."""
import sys
import time
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from qwenmesh.mesh_bus import MessageBus, _norm_path


def test_file_locks():
    """Verify file locking with TTL works correctly."""
    print("Testing file locking implementation (Design Decision #8)...\n")
    
    # Use a temp DB so we don't interfere with the real mesh
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "mesh_test.db"
        bus_a = MessageBus("AGENT_A", db_path=db)
        bus_b = MessageBus("AGENT_B", db_path=db)
        bus_ctrl = MessageBus("CTRL", db_path=db)
        
        # Test 1: Basic acquire
        print("1. Basic lock acquire...")
        ok = bus_a.acquire_lock("src/auth.js")
        assert ok is True, "Agent A should acquire"
        info = bus_a.check_lock("src/auth.js")
        assert info is not None
        assert info["holder"] == "AGENT_A"
        print(f"   [OK] Agent A locked src/auth.js (expires: {info['expires_at'][:19]})")
        
        # Test 2: Contention
        print("\n2. Contention (Agent B tries same path)...")
        ok = bus_b.acquire_lock("src/auth.js")
        assert ok is False, "Agent B should be blocked"
        info = bus_b.check_lock("src/auth.js")
        assert info is not None
        assert info["holder"] == "AGENT_A"
        print(f"   [OK] Agent B blocked; A still holds")
        
        # Test 3: Release by holder
        print("\n3. Release by holder...")
        ok = bus_a.release_lock("src/auth.js")
        assert ok is True
        assert bus_a.check_lock("src/auth.js") is None
        print(f"   [OK] Released")
        
        # Test 4: Release by non-holder fails
        print("\n4. Release by non-holder fails...")
        bus_a.acquire_lock("src/db.js")
        ok = bus_b.release_lock("src/db.js")
        assert ok is False
        assert bus_a.check_lock("src/db.js") is not None
        print(f"   [OK] Non-holder cannot release")
        
        # Test 5: Break lock by leader
        print("\n5. Break lock (leader force-release)...")
        ok = bus_ctrl.break_lock("src/db.js")
        assert ok is True
        assert bus_ctrl.check_lock("src/db.js") is None
        print(f"   [OK] Leader broke lock")
        
        # Test 6: TTL expiry
        print("\n6. TTL expiry (0.5s TTL, sleep 0.8s)...")
        bus_a.acquire_lock("src/cache.js", ttl_seconds=0.5)
        time.sleep(0.8)
        ok = bus_b.acquire_lock("src/cache.js")
        assert ok is True, "B should acquire after A's lock expired"
        info = bus_b.check_lock("src/cache.js")
        assert info is not None
        assert info["holder"] == "AGENT_B"
        print(f"   [OK] B acquired after TTL expiry")
        
        # Test 7: All-or-nothing acquire_locks
        print("\n7. All-or-nothing acquire_locks...")
        bus_b.release_lock("src/cache.js")
        bus_a.acquire_lock("src/x.js")
        acquired, failed = bus_b.acquire_locks(
            ["src/y.js", "src/x.js", "src/z.js"])
        assert acquired == [], "Should fail atomically"
        # Paths are normalized in the returned list
        assert _norm_path("src/x.js") in failed
        # Verify y.js and z.js were NOT partially locked by B
        assert bus_b.check_lock("src/y.js") is None
        assert bus_b.check_lock("src/z.js") is None
        # A still holds x.js
        assert bus_a.check_lock("src/x.js") is not None
        assert bus_a.check_lock("src/x.js")["holder"] == "AGENT_A"
        print(f"   [OK] Atomic rollback on partial conflict")
        
        # Test 8: Path normalization (Windows only)
        print("\n8. Path normalization (Windows case/sep invariant)...")
        if sys.platform == "win32":
            bus_a.release_lock("src/x.js")
            ok = bus_a.acquire_lock("C:/Foo/Bar.js")
            assert ok is True
            ok = bus_b.acquire_lock("c:\\foo\\bar.js")
            assert ok is False, "Should be same path"
            print(f"   [OK] C:/Foo/Bar.js == c:\\foo\\bar.js")
        else:
            print(f"   [SKIP] Not on Windows")
        
        # Test 9: Refresh locks owned
        print("\n9. Refresh locks (extend TTL)...")
        bus_a.acquire_lock("src/long.js", ttl_seconds=2)
        time.sleep(1)
        refreshed = bus_a.refresh_locks_owned(ttl_seconds=10)
        assert refreshed >= 1
        info = bus_a.check_lock("src/long.js")
        assert info is not None
        print(f"   [OK] Refreshed {refreshed} lock(s); new expires: {info['expires_at'][:19]}")
        
        # Test 10: list_locks
        print("\n10. list_locks (active only)...")
        locks = bus_a.list_locks()
        print(f"   Active locks: {len(locks)}")
        for l in locks:
            print(f"     - {l['path']} held by {l['holder']}")
        assert all(isinstance(l, dict) for l in locks)
        print(f"   [OK] Returned {len(locks)} active lock(s)")
    
    print("\n[SUCCESS] All file locking tests passed!")
    return True


if __name__ == "__main__":
    try:
        test_file_locks()
        sys.exit(0)
    except AssertionError as e:
        print(f"\n[FAIL] Test failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    except Exception as e:
        print(f"\n[FAIL] Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
