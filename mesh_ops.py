"""mesh_ops.py - shared low-level helpers for the QwenMesh V2 start/stop tooling.

Used by start_mesh.py and stop_mesh.py. Pure stdlib (no qwenmesh import)
so it works even when the bus DB is in a weird state.
"""
from __future__ import annotations

import csv
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Windows consoles default to cp1252/cp858 - never crash on unicode output
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - not reconfigurable (piped etc.)
        pass

# ----------------------------------------------------------------- paths
PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = DATA_DIR / "logs"
DB_PATH = DATA_DIR / "mesh_bus.db"
STATE_FILE = DATA_DIR / "mesh_state.json"
OPS_LOG = LOGS_DIR / "mesh_ops.log"
AGENTS_CSV = Path.home() / "AgentBus" / "agents.csv"

PYTHON_WORKERS = ["PW1", "PW2"]
DEFAULT_GUI_AGENTS = ["C"]

CDP_READY_TIMEOUT = 150.0   # max seconds to wait for a Qwen CDP port
HB_FRESH_TIMEOUT = 90.0     # max seconds to wait for bus heartbeats
HB_MAX_AGE = 60.0           # a heartbeat newer than this counts as alive

CREATE_NO_WINDOW = 0x08000000  # win32 flag: no console window for children


# ----------------------------------------------------------------- logging
def ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def log(msg: str) -> None:
    """Print to console AND append to data/logs/mesh_ops.log."""
    line = f"[{ts()}] {msg}"
    print(line, flush=True)
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with open(OPS_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


# ----------------------------------------------------------------- registry
def load_registry() -> dict[str, dict]:
    """Load ~/AgentBus/agents.csv -> {NAME: {port, exe, profile, role}}."""
    reg: dict[str, dict] = {}
    if not AGENTS_CSV.is_file():
        return reg
    with open(AGENTS_CSV, encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("Name") or "").strip().upper()
            if not name:
                continue
            reg[name] = {
                "port": int(row["Port"]),
                "exe": Path(row["Exe"]),
                "profile": Path(row.get("Profile") or
                                Path.home() / f"QwenAgent{name}"),
                "role": (row.get("Role") or "worker").strip().lower(),
            }
    return reg


# ----------------------------------------------------------------- state file
def read_state() -> dict:
    if STATE_FILE.is_file():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(state, dict) and "components" in state:
                return state
        except (json.JSONDecodeError, OSError):
            log("!! state file corrupt - starting fresh")
    return {"components": {}}


def write_state(state: dict) -> None:
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    state.setdefault("project_root", str(PROJECT_ROOT))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


# ----------------------------------------------------------------- process utils
def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    r = subprocess.run(["tasklist", "/nh", "/fi", f"PID eq {pid}"],
                       capture_output=True, text=True)
    return str(pid) in (r.stdout or "")


def wait_pid_dead(pid: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.5)
    return not pid_alive(pid)


def kill_tree(pid: int) -> bool:
    """Force-kill a process and its whole tree (Qwen children included)."""
    if not pid_alive(pid):
        return True
    r = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, text=True)
    ok = r.returncode == 0
    wait_pid_dead(pid, timeout=8.0)
    return ok


def kill_pid(pid: int) -> bool:
    """Force-kill ONE process only (never its tree). Used for orphan python
    processes, where /T could take down unrelated children."""
    if not pid_alive(pid):
        return True
    r = subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                       capture_output=True, text=True)
    ok = r.returncode == 0
    wait_pid_dead(pid, timeout=8.0)
    return ok


def port_open(port: int, timeout: float = 2.0) -> bool:
    """True if a CDP endpoint answers on 127.0.0.1:<port>."""
    try:
        url = f"http://127.0.0.1:{port}/json/version"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def wait_for(fn, timeout: float, poll: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return True
        time.sleep(poll)
    return bool(fn())


def list_processes() -> list[dict]:
    """All processes via CIM: [{pid, ppid, name, cmdline}] (name lowercased)."""
    ps_cmd = ("Get-CimInstance Win32_Process | "
              "Select-Object ProcessId,ParentProcessId,Name,CommandLine | "
              "ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd],
                           capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return []
    if r.returncode != 0:
        return []
    try:
        data = json.loads(r.stdout or "[]")
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = [data]
    return [{"pid": p.get("ProcessId"),
             "ppid": p.get("ParentProcessId"),
             "name": (p.get("Name") or "").lower(),
             "cmdline": p.get("CommandLine") or ""}
            for p in data if p.get("ProcessId")]


def protected_pids(procs: list[dict] | None = None) -> set[int]:
    """PIDs that must NEVER be killed: ourselves, every ancestor up the
    chain, and every descendant.  Desktop Commander may run our scripts
    through intermediate python/powershell hosts whose command lines also
    contain 'start_mesh.py'/'stop_mesh.py' - killing any of those would
    kill us mid-run.
    """
    if procs is None:
        procs = list_processes()
    by_pid = {p["pid"]: p for p in procs if p.get("pid")}
    me = os.getpid()
    protected: set[int] = set()
    # walk up the ancestor chain
    cur: int | None = me
    hops = 0
    while cur and cur in by_pid and hops < 64:
        protected.add(cur)
        cur = by_pid[cur].get("ppid")
        hops += 1
    protected.add(me)
    # collect every descendant (BFS)
    frontier = [me]
    while frontier:
        nxt: list[int] = []
        for pid in frontier:
            for p in procs:
                if p.get("ppid") == pid and p["pid"] not in protected:
                    protected.add(p["pid"])
                    nxt.append(p["pid"])
        frontier = nxt
    return protected


def is_mesh_python(cmdline: str) -> bool:
    """True for python processes that belong to the mesh tooling."""
    return any(mark in cmdline for mark in (
        "qwenmesh.", "start_mesh.py", "stop_mesh.py"))


def is_mesh_qwen(cmdline: str, registry: dict[str, dict]) -> bool:
    """True for Qwen.exe instances using one of OUR QwenAgent* profiles."""
    if "--user-data-dir=" not in cmdline:
        return False
    return any(f"QwenAgent{n}" in cmdline for n in registry)


# ----------------------------------------------------------------- bus inspection
def parse_ts(s: str | None) -> datetime | None:
    """Parse the bus's UTC timestamps ('2026-08-06T17:41:08.123Z')."""
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def seconds_since(s: str | None) -> float | None:
    t = parse_ts(s)
    if t is None:
        return None
    return (datetime.now(timezone.utc) - t).total_seconds()


def bus_agents_snapshot() -> dict[str, dict]:
    """Read-only view of the agents table. {} when the DB is unreadable."""
    if not DB_PATH.is_file():
        return {}
    try:
        with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True,
                             timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT name, role, kind, status, last_seen, current_task "
                "FROM agents").fetchall()
        return {(r["name"] or "").upper(): dict(r) for r in rows}
    except sqlite3.Error:
        return {}


def checkpoint_db() -> bool:
    """Flush the SQLite WAL (call only when no mesh process is running)."""
    if not DB_PATH.is_file():
        return False
    try:
        with sqlite3.connect(DB_PATH, timeout=10) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        return True
    except sqlite3.Error as exc:
        log(f"!! WAL checkpoint failed: {exc}")
        return False


# ----------------------------------------------------------------- plan & commands
def build_plan(registry: dict[str, dict], gui_agents: list[str],
               only: list[str] | None = None) -> dict[str, dict]:
    """The full desired component set for one mesh run.

    One bridge process per Qwen agent (it also launches + crash-relaunches
    its own Qwen app via --auto-launch), the two python workers, the monitor.
    """
    gui = {g.upper() for g in gui_agents}
    plan: dict[str, dict] = {}
    for name in sorted(registry):
        spec = registry[name]
        plan[f"bridge_{name}"] = {
            "kind": "qwen_bridge",
            "agent": name,
            "port": spec["port"],
            "profile": str(spec["profile"]),
            "role": spec["role"],
            "headless": name not in gui,
        }
    for pw in PYTHON_WORKERS:
        plan[f"python_{pw}"] = {"kind": "python_worker", "agent": pw}
    plan["monitor"] = {"kind": "monitor", "agent": "MONITOR"}

    if only:
        wanted = set()
        for token in only:
            t = token.strip().upper()
            if not t:
                continue
            for key, comp in plan.items():
                if comp["agent"] == t or key.upper() == t:
                    wanted.add(key)
        plan = {k: v for k, v in plan.items() if k in wanted}
    return plan


def component_cmd(comp: dict, py_exe: str) -> list[str]:
    kind = comp["kind"]
    if kind == "qwen_bridge":
        cmd = [py_exe, "-m", "qwenmesh.qwen_agent", "worker",
               "--agent-id", comp["agent"], "--auto-launch", "--poll", "2.0"]
        if comp.get("headless"):
            cmd.append("--headless")
        return cmd
    if kind == "python_worker":
        return [py_exe, "-m", "qwenmesh.python_agent",
                "--agent-id", comp["agent"]]
    if kind == "monitor":
        return [py_exe, "-m", "qwenmesh.monitor", "--interval", "15"]
    raise ValueError(f"unknown component kind: {kind}")
