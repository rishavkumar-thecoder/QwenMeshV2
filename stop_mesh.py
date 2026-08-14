"""stop_mesh.py - clean shutdown for the QwenMesh V2 mesh.

Kills every component recorded in data/mesh_state.json (process trees
included, so each bridge takes its Qwen app and MCP children with it),
sweeps any leftover orphans, then checkpoints the bus DB WAL.

Usage:
  stop_mesh.py                 stop everything
  stop_mesh.py --agents C,G    stop only those agents' bridges
  stop_mesh.py --no-orphans    skip the orphan sweep
  stop_mesh.py --no-checkpoint skip the WAL checkpoint
"""
from __future__ import annotations

import argparse
import sys

import mesh_ops as mo


def stop_components(state: dict, agents: set[str] | None) -> list[str]:
    """Kill state-tracked components. Returns keys that were stopped."""
    stopped: list[str] = []
    comps = state.get("components", {})
    for key in sorted(comps):
        comp = comps[key]
        if agents and comp.get("agent") not in agents:
            continue
        pid = comp.get("pid")
        if pid and mo.pid_alive(pid):
            mo.log(f"   stopping {key} (pid {pid}) + process tree")
            mo.kill_tree(pid)
        else:
            mo.log(f"   {key}: not running (stale entry)")
        comps.pop(key, None)
        stopped.append(key)
    return stopped


def sweep_orphans(registry: dict) -> int:
    """Kill anything mesh-like that survived (Qwen apps first, then python)."""
    procs = mo.list_processes()
    if not procs:
        mo.log("   (process scan unavailable - orphan sweep skipped)")
        return 0
    protected = mo.protected_pids(procs)
    killed = 0
    for p in procs:
        if p["pid"] in protected:
            continue
        if p["name"] == "qwen.exe" and mo.is_mesh_qwen(p["cmdline"], registry):
            mo.log(f"   killing leftover Qwen pid={p['pid']}")
            mo.kill_tree(p["pid"])
            killed += 1
    procs = mo.list_processes()
    protected = mo.protected_pids(procs)
    for p in procs:
        if p["pid"] in protected:
            continue
        if p["name"] == "python.exe" and mo.is_mesh_python(p["cmdline"]):
            mo.log(f"   killing leftover mesh python pid={p['pid']} "
                   f"({p['cmdline'][:60]}...)")
            mo.kill_pid(p["pid"])  # not kill_tree - avoid collateral
            killed += 1
    return killed


def main() -> int:
    ap = argparse.ArgumentParser(
        description="QwenMesh V2 - clean mesh shutdown")
    ap.add_argument("--agents", default="",
                    help="comma-separated subset of agents to stop "
                         "(e.g. C,G or PW1)")
    ap.add_argument("--no-orphans", action="store_true",
                    help="skip the leftover-process sweep")
    ap.add_argument("--no-checkpoint", action="store_true",
                    help="skip the WAL checkpoint")
    args = ap.parse_args()

    mo.log("╔════════════════════════════════════════════════════╗")
    mo.log("║        QwenMesh V2 — Mesh Shutdown                 ║")
    mo.log("╚════════════════════════════════════════════════════╝")

    registry = mo.load_registry()
    state = mo.read_state()
    agents = {a.strip().upper() for a in args.agents.split(",")
              if a.strip()} or None
    full_stop = agents is None

    mo.log("── stopping tracked components")
    if not state.get("components"):
        mo.log("   (state file empty - nothing tracked)")
    stopped = stop_components(state, agents)

    if not args.no_orphans:
        mo.log("── sweeping leftover processes")
        n = sweep_orphans(registry)
        mo.log(f"   removed {n} leftover process(es)")

    if full_stop and not args.no_checkpoint:
        # only safe when nothing mesh-related is left
        if mo.checkpoint_db():
            mo.log("── WAL checkpoint done")

    mo.write_state(state)
    remaining = len(state.get("components", {}))
    mo.log("")
    if full_stop:
        mo.log("SHUTDOWN COMPLETE - mesh is down.")
    else:
        mo.log(f"stopped {len(stopped)} component(s); "
               f"{remaining} still tracked as running.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
