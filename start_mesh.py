"""start_mesh.py - the perfect, idempotent QwenMesh V2 startup orchestrator.

Starts the whole mesh, verifies it, and records everything in
data/mesh_state.json so stop/status/restart always know what is running.

Components started (one hidden process each):
  bridge_C            qwen_agent worker --auto-launch        (GUI leader)
  bridge_A/B/D/F/G    qwen_agent worker --auto-launch --headless
  python_PW1/PW2      python_agent
  monitor             monitor --interval 15

Each Qwen bridge auto-launches (and crash-relaunches) its own Qwen Desktop
instance, so a single process per agent covers both the app and the bridge.

Phases:
  0 preflight   venv / DB schema / registry / exe paths / node
  1 reconcile   state file -> which components are already alive
  2 clean       optional: kill orphans (--clean) or everything (--restart)
  3 launch      everything missing, in parallel, logs -> data/logs/
  4 verify      CDP ports + bus heartbeats (parallel, with timeouts)
  5 report      summary table + refreshed state file

Usage:
  start_mesh.py                  start whatever is missing (safe to re-run)
  start_mesh.py --restart        kill known components first, then start all
  start_mesh.py --clean          also kill orphan mesh processes not in state
  start_mesh.py --only C,G,PW1   start a subset
  start_mesh.py --gui C,G        override which Qwen agents get a GUI
  start_mesh.py --status         health report only, changes nothing
  start_mesh.py --dry-run        show the plan, change nothing
"""
from __future__ import annotations

import argparse
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import mesh_ops as mo

PY_EXE = Path(sys.executable)
_log_handles: list = []   # keep child-process log files open


# ----------------------------------------------------------------- phase 0
def preflight(registry: dict[str, dict]) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors abort the startup."""
    errors: list[str] = []
    warns: list[str] = []

    if ".venv" not in str(PY_EXE):
        errors.append(f"not running under the project venv: {PY_EXE}\n"
                      f"   use: .venv\\Scripts\\python.exe start_mesh.py")

    if not mo.AGENTS_CSV.is_file():
        errors.append(f"agent registry missing: {mo.AGENTS_CSV}")
    elif not registry:
        errors.append(f"agent registry empty: {mo.AGENTS_CSV}")

    for name, spec in sorted(registry.items()):
        if not spec["exe"].is_file():
            errors.append(f"agent {name}: Qwen exe missing: {spec['exe']}")

    if not mo.DB_PATH.is_file():
        mo.log("-- mesh_bus.db missing - initializing schema")
        try:
            sys.path.insert(0, str(mo.PROJECT_ROOT))
            from qwenmesh.mesh_bus import MessageBus
            MessageBus("BOOT")  # constructor creates the schema
        except Exception as exc:  # noqa: BLE001
            errors.append(f"could not initialize bus DB: {exc}")

    r = subprocess.run(["where", "node"], capture_output=True, text=True)
    if r.returncode != 0:
        warns.append("node.exe not on PATH - desktop_commander MCP "
                     "will not work inside Qwen agents")

    # DB must be writable
    try:
        with sqlite3.connect(mo.DB_PATH, timeout=5) as conn:
            conn.execute("SELECT 1 FROM agents LIMIT 1")
    except sqlite3.Error as exc:
        errors.append(f"bus DB unreadable: {exc}")

    return errors, warns


# ----------------------------------------------------------------- phase 2
def kill_known_components(state: dict, registry: dict) -> int:
    """Kill every component recorded in the state file (tree included)."""
    killed = 0
    for key, comp in list(state.get("components", {}).items()):
        pid = comp.get("pid")
        if pid and mo.pid_alive(pid):
            mo.log(f"   killing {key} (pid {pid}) + its process tree")
            if mo.kill_tree(pid):
                killed += 1
        state["components"].pop(key, None)
    return killed


def kill_orphans(registry: dict, keep_pids: set[int]) -> int:
    """Kill mesh processes/Qwen instances we do NOT track in the state file.

    Never touches the user's normal Qwen install (different profile dir)
    or Desktop Commander's own node processes.
    """
    procs = mo.list_processes()
    if not procs:
        mo.log("   (process scan unavailable - skipping orphan cleanup)")
        return 0
    protected = mo.protected_pids(procs) | keep_pids
    killed = 0

    # 1) Qwen apps using our QwenAgent* profiles (kill first: their MCP
    #    stdio children exit when the parent dies)
    for p in procs:
        if p["pid"] in protected:
            continue
        if p["name"] == "qwen.exe" and mo.is_mesh_qwen(p["cmdline"], registry):
            mo.log(f"   killing orphan Qwen pid={p['pid']} "
                   f"({p['cmdline'][:70]}...)")
            mo.kill_tree(p["pid"])
            killed += 1

    # 2) python processes running mesh tooling that we don't own
    procs = mo.list_processes()  # rescan: Qwen kills may have freed children
    protected = mo.protected_pids(procs) | keep_pids
    for p in procs:
        if p["pid"] in protected:
            continue
        if p["name"] == "python.exe" and mo.is_mesh_python(p["cmdline"]):
            mo.log(f"   killing orphan mesh python pid={p['pid']} "
                   f"({p['cmdline'][:70]}...)")
            mo.kill_pid(p["pid"])  # not kill_tree - avoid collateral
            killed += 1
    return killed


# ----------------------------------------------------------------- phase 3
def launch_component(key: str, comp: dict) -> dict:
    """Spawn one component hidden, logging to data/logs/<key>.log."""
    cmd = mo.component_cmd(comp, str(PY_EXE))
    mo.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logfile = mo.LOGS_DIR / f"{key}.log"
    fh = open(logfile, "a", encoding="utf-8")
    _log_handles.append(fh)
    fh.write(f"\n===== {datetime.now().isoformat()} "
             f"launched by start_mesh: {' '.join(cmd)}\n")
    fh.flush()
    proc = subprocess.Popen(
        cmd,
        cwd=str(mo.PROJECT_ROOT),
        stdout=fh,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        creationflags=mo.CREATE_NO_WINDOW,
    )
    entry = dict(comp)
    entry.update({
        "pid": proc.pid,
        "log": str(logfile),
        "cmd": " ".join(cmd),
        "started_at": datetime.now(timezone.utc).isoformat(),
    })
    mode = "GUI" if (comp["kind"] == "qwen_bridge"
                     and not comp.get("headless")) else "hidden"
    mo.log(f"   launched {key:<13} pid={proc.pid:<7} {mode:<7} "
           f"log=data/logs/{key}.log")
    return entry


# ----------------------------------------------------------------- phase 4
def verify_cdp(components: dict, registry: dict) -> dict[str, bool]:
    """Wait (in parallel) for every Qwen agent's CDP port to answer."""
    targets = {c["agent"]: c["port"] for c in components.values()
               if c.get("kind") == "qwen_bridge" and c["agent"] in registry}
    ok: dict[str, bool] = {}
    if not targets:
        return ok
    mo.log(f"-- verifying CDP ports (parallel, up to "
           f"{mo.CDP_READY_TIMEOUT:.0f}s)")
    pending = dict(targets)
    deadline = time.monotonic() + mo.CDP_READY_TIMEOUT
    while pending and time.monotonic() < deadline:
        for agent in list(pending):
            if mo.port_open(pending[agent]):
                ok[agent] = True
                mo.log(f"   [ok] CDP :{pending[agent]}  agent {agent}")
                del pending[agent]
        if pending:
            time.sleep(2.0)
    for agent, port in pending.items():
        ok[agent] = False
        mo.log(f"   [!!] CDP :{port}  agent {agent}  NOT READY "
               f"(check data/logs/bridge_{agent}.log)")
    return ok


def verify_heartbeats(components: dict) -> dict[str, bool]:
    """Wait until every worker has a fresh heartbeat on the bus."""
    expected = {c["agent"] for c in components.values()
                if c.get("kind") in ("qwen_bridge", "python_worker")}
    ok: dict[str, bool] = {}
    if not expected:
        return ok
    mo.log(f"-- verifying bus heartbeats (up to {mo.HB_FRESH_TIMEOUT:.0f}s)")
    remaining = set(expected)
    deadline = time.monotonic() + mo.HB_FRESH_TIMEOUT
    while remaining and time.monotonic() < deadline:
        snap = mo.bus_agents_snapshot()
        for agent in list(remaining):
            row = snap.get(agent)
            age = mo.seconds_since((row or {}).get("last_seen"))
            if age is not None and age <= mo.HB_MAX_AGE:
                ok[agent] = True
                remaining.discard(agent)
        if remaining:
            time.sleep(3.0)
    for agent in remaining:
        ok[agent] = False
        mo.log(f"   [!!] no fresh heartbeat for {agent}")
    return ok


# ----------------------------------------------------------------- phase 5
def print_report(state: dict, cdp_ok: dict, hb_ok: dict) -> bool:
    """Final table. Returns True when every component is healthy."""
    mo.log("")
    mo.log("=" * 84)
    mo.log(f"{'COMPONENT':<14}{'AGENT':<8}{'MODE':<10}{'PID':<9}"
           f"{'CDP':<7}{'BUS':<9}{'STATUS'}")
    mo.log("-" * 84)
    all_ok = True
    for key in sorted(state.get("components", {})):
        c = state["components"][key]
        pid = c.get("pid", 0)
        alive = mo.pid_alive(pid)
        is_bridge = c.get("kind") == "qwen_bridge"
        mode = ("GUI" if is_bridge and not c.get("headless")
                else "headless" if is_bridge else "hidden")
        agent = c.get("agent", "-")
        cdp = ("ok" if cdp_ok.get(agent) else "DOWN") if is_bridge else "-"
        if c.get("kind") == "monitor":
            bus = "n/a"
        else:
            bus = "ok" if hb_ok.get(agent) else "silent"
        healthy = alive and cdp != "DOWN" and bus in ("ok", "n/a")
        if not healthy:
            all_ok = False
        status = "OK" if healthy else ("DEAD" if not alive else "CHECK")
        mo.log(f"{key:<14}{agent:<8}{mode:<10}{pid:<9}{cdp:<7}{bus:<9}{status}")
    mo.log("=" * 84)
    return all_ok


def print_next_steps(all_ok: bool) -> None:
    py = r".venv\Scripts\python.exe"
    mo.log("")
    if all_ok:
        mo.log("Mesh is UP. Useful commands:")
    else:
        mo.log("Mesh is NOT fully healthy. Check the CHECK/DOWN rows above,")
        mo.log("then inspect logs in data/logs/ and retry:")
    mo.log(f"  {py} -m qwenmesh.meshctl dashboard    live status panel")
    mo.log(f"  {py} -m qwenmesh.meshctl agents       agent table")
    mo.log(f"  {py} -m qwenmesh.meshctl status       bus stats")
    mo.log("  stop_mesh.py                          shut everything down")


# ----------------------------------------------------------------- status mode
def cmd_status(registry: dict) -> int:
    """Health report without changing anything."""
    state = mo.read_state()
    snap = mo.bus_agents_snapshot()
    mo.log("── QwenMesh V2 status ─────────────────────────────────")
    mo.log(f"{'COMPONENT':<14}{'AGENT':<8}{'PID':<9}{'ALIVE':<7}"
           f"{'CDP':<7}{'LAST HEARTBEAT'}")
    mo.log("-" * 70)
    comps = state.get("components", {})
    if not comps:
        mo.log("(state file empty - mesh was never started by start_mesh.py)")
    for key in sorted(comps):
        c = comps[key]
        pid = c.get("pid", 0)
        alive = "yes" if mo.pid_alive(pid) else "NO"
        is_bridge = c.get("kind") == "qwen_bridge"
        cdp = ("ok" if mo.port_open(c.get("port", 0)) else "DOWN") \
            if is_bridge else "-"
        agent = c.get("agent", "-")
        row = snap.get(agent) or {}
        age = mo.seconds_since(row.get("last_seen"))
        hb = f"{age:.0f}s ago" if age is not None else "never"
        mo.log(f"{key:<14}{agent:<8}{pid:<9}{alive:<7}{cdp:<7}{hb}")
    mo.log("")
    mo.log("Bus agents table:")
    if not snap:
        mo.log("  (empty)")
    for name in sorted(snap):
        row = snap[name]
        age = mo.seconds_since(row.get("last_seen"))
        hb = f"{age:.0f}s ago" if age is not None else "never"
        mo.log(f"  {name:<8}{row.get('role', '?'):<8}"
               f"{row.get('kind', '?'):<8}{row.get('status', '?'):<9}{hb}")
    return 0


# ----------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(
        description="QwenMesh V2 - perfect idempotent mesh startup")
    ap.add_argument("--restart", action="store_true",
                    help="kill known components first, then start all")
    ap.add_argument("--clean", action="store_true",
                    help="also kill orphan mesh processes not in the state file")
    ap.add_argument("--only", default="",
                    help="comma-separated subset (e.g. C,G,PW1)")
    ap.add_argument("--gui", default=",".join(mo.DEFAULT_GUI_AGENTS),
                    help="comma-separated Qwen agents that get a visible GUI")
    ap.add_argument("--status", action="store_true",
                    help="report health only, change nothing")
    ap.add_argument("--dry-run", action="store_true",
                    help="show the plan only, change nothing")
    args = ap.parse_args()

    mo.log("╔════════════════════════════════════════════════════╗")
    mo.log("║        QwenMesh V2 — Perfect Mesh Startup          ║")
    mo.log("╚════════════════════════════════════════════════════╝")
    registry = mo.load_registry()

    if args.status:
        return cmd_status(registry)

    gui_agents = [g for g in args.gui.split(",") if g.strip()]
    only = [t for t in args.only.split(",") if t.strip()] or None
    plan = mo.build_plan(registry, gui_agents, only=only)

    mo.log(f"plan: {len(plan)} components -> "
           f"{', '.join(sorted(plan))}")
    if args.dry_run:
        for key in sorted(plan):
            c = plan[key]
            mo.log(f"  {key:<13} {' '.join(mo.component_cmd(c, str(PY_EXE)))}")
        return 0

    # ---- phase 0: preflight --------------------------------------
    mo.log("── phase 0: preflight")
    errors, warns = preflight(registry)
    for w in warns:
        mo.log(f"   [warn] {w}")
    if errors:
        for e in errors:
            mo.log(f"   [ERROR] {e}")
        mo.log("preflight failed - fix the errors above and retry.")
        return 2
    mo.log("   preflight ok")

    # ---- phase 1: reconcile with state file -----------------------
    mo.log("── phase 1: reconcile")
    state = mo.read_state()
    alive_comps: dict[str, dict] = {}
    for key, comp in plan.items():
        old = state.get("components", {}).get(key)
        if old and old.get("pid") and mo.pid_alive(old["pid"]):
            alive_comps[key] = old
            mo.log(f"   {key:<13} already running (pid {old['pid']}) - reusing")
        elif old:
            mo.log(f"   {key:<13} stale state entry (pid dead) - will launch")

    # ---- phase 2: clean / restart ---------------------------------
    if args.restart:
        mo.log("── phase 2: restart -> killing known components")
        kill_known_components(state, registry)
        alive_comps = {}
        args.clean = True  # restart implies a full orphan sweep
    if args.clean:
        mo.log("── phase 2: orphan sweep")
        keep = {c["pid"] for c in alive_comps.values()}
        n = kill_orphans(registry, keep)
        mo.log(f"   removed {n} orphan process(es)")
        if not any(mo.pid_alive(c.get("pid")) for c in state.get(
                "components", {}).values()):
            if mo.checkpoint_db():
                mo.log("   WAL checkpoint done")

    # ---- phase 3: launch what is missing ---------------------------
    mo.log("── phase 3: launch")
    missing = {k: c for k, c in plan.items() if k not in alive_comps}
    if not missing:
        mo.log("   nothing to launch - all components already running")
    # bridges first (they boot the slow Qwen apps), then the rest
    for key in sorted(missing, key=lambda k: 0 if missing[k]["kind"]
                      == "qwen_bridge" else 1):
        entry = launch_component(key, missing[key])
        state.setdefault("components", {})[key] = entry
        mo.write_state(state)  # checkpoint state after every launch
    # drop entries for components not in this run's plan (e.g. --only)
    # only when they are dead; live out-of-plan components are left alone
    for key in list(state.get("components", {})):
        if key not in plan:
            old = state["components"][key]
            if not mo.pid_alive(old.get("pid")):
                state["components"].pop(key, None)

    # ---- phase 4: verify -------------------------------------------
    mo.log("── phase 4: verify")
    cdp_ok = verify_cdp(state["components"], registry)
    hb_ok = verify_heartbeats(state["components"])

    # ---- phase 5: report -------------------------------------------
    mo.write_state(state)
    all_ok = print_report(state, cdp_ok, hb_ok)
    print_next_steps(all_ok)
    mo.log("")
    mo.log("STARTUP " + ("SUCCESSFUL" if all_ok else
                         "FINISHED WITH WARNINGS (see CHECK rows)"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
