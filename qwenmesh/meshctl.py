"""meshctl - terminal control center for Qwen Mesh v2.

Usage examples:
    python -m qwenmesh.meshctl status
    python -m qwenmesh.meshctl agents
    python -m qwenmesh.meshctl send --to PW1 --text '{"ping":1}' --type chat
    python -m qwenmesh.meshctl read --limit 5
    python -m qwenmesh.meshctl mission run missions/sample_deterministic.yaml
    python -m qwenmesh.meshctl mission list
    python -m qwenmesh.meshctl monitor --once
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from .config import MISSIONS_DIR
from .mesh_bus import MessageBus

CLI_ID = "CTRL"


def _bus() -> MessageBus:
    return MessageBus(CLI_ID)


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def cmd_status(args: argparse.Namespace) -> int:
    bus = _bus()
    out = bus.stats()
    # attach mission summary
    from contextlib import closing
    with closing(bus._connect()) as conn:
        missions = conn.execute(
            "SELECT mission_id, status, updated_at FROM missions "
            "ORDER BY updated_at DESC LIMIT 5").fetchall()
    out["recent_missions"] = [dict(m) for m in missions]
    _print_json(out)
    return 0


def cmd_agents(args: argparse.Namespace) -> int:
    agents = _bus().list_agents()
    
    # Print header
    print(f"\n{'Agent':<8} {'Role':<10} {'Kind':<8} {'Status':<10} "
          f"{'Last Seen':<20} {'Current Task':<15} {'Progress'}")
    print("=" * 100)
    
    for agent in agents:
        name = agent.get('name', '?')
        role = agent.get('role', '?')
        kind = agent.get('kind', '?')
        status = agent.get('status', 'offline')
        last_seen = agent.get('last_seen', '')[:19] if agent.get('last_seen') else 'never'
        current_task = agent.get('current_task') or '-'
        
        # Parse and format progress
        progress_info = agent.get('progress_parsed')
        if progress_info:
            pct = progress_info.get('progress', '?')
            action = progress_info.get('current_action', '')
            progress_str = f"{pct} - {action[:30]}"
        else:
            progress_str = agent.get('progress') or '-'
        
        # Status color coding (just text, no ANSI for now)
        status_display = status
        if status == 'online':
            status_display = f"{status} [OK]"
        elif status == 'offline':
            status_display = f"{status} [X]"
        
        print(f"{name:<8} {role:<10} {kind:<8} {status_display:<10} "
              f"{last_seen:<20} {current_task:<15} {progress_str}")
    
    print()
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    bus = _bus()
    msg_id = bus.send(
        args.to, args.text, msg_type=args.type,
        priority=args.priority, mission_id=args.mission or None)
    print(f"sent {msg_id} -> {args.to.upper()}")
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    bus = MessageBus(args.agent.upper())
    msgs = bus.receive(limit=args.limit)
    if not msgs:
        print("(inbox empty)")
        return 0
    for m in msgs:
        print(f"--- {m['msg_id']} | from {m['from_agent']} "
              f"| {m['msg_type']} | {m['created_at']}")
        print(m["payload"])
        if args.ack:
            bus.ack(m["msg_id"])
    if not args.ack:
        print("\n(not acked; use --ack to mark processed)")
    return 0


def cmd_mission_run(args: argparse.Namespace) -> int:
    from .mission_controller import run_mission_file
    py_agents = [a for a in args.python_agents.split(",") if a]
    qw_agents = [a for a in args.qwen_agents.split(",") if a]
    print(f"running mission {args.mission_yaml} "
          f"(python workers: {py_agents or 'NONE'})")
    print("NOTE: workers must be running, e.g.:")
    print("  python -m qwenmesh.python_agent --agent-id PW1")
    report = asyncio.run(
        run_mission_file(args.mission_yaml, py_agents, qw_agents))
    print("\n=== TASK RESULTS ===")
    for task_id, st in report["tasks"].items():
        result_preview = str(st.get("result") or "")[:100]
        print(f"  [{st['status']:>7}] {task_id}: {result_preview}")
    print(f"\nsuccess: {report['success']}")
    print(f"report:  {report['report_path']}")
    return 0 if report["success"] else 1



def cmd_mission_list(args: argparse.Namespace) -> int:
    """List mission YAML definitions and completed mission reports."""
    defs = sorted(MISSIONS_DIR.glob("*.yaml"))
    print("=== MISSION DEFINITIONS ===")
    for d in defs:
        print(f"  {d.name}")
    if not defs:
        print("  (none)")
    runs = sorted(
        (p for p in MISSIONS_DIR.iterdir()
         if p.is_dir() and p.name.startswith("m_")),
        key=lambda p: p.name, reverse=True)
    print("\n=== MISSION RUNS (newest first) ===")
    for r in runs[: args.limit]:
        report_file = r / "report.json"
        if report_file.exists():
            try:
                rep = json.loads(report_file.read_text(encoding="utf-8"))
                mark = "OK " if rep.get("success") else "FAIL"
                print(f"  [{mark}] {r.name}  {rep.get('name', '')}")
            except (json.JSONDecodeError, OSError):
                print(f"  [??] {r.name}  (corrupt report)")
        else:
            print(f"  [..] {r.name}  (no report yet)")
    if not runs:
        print("  (none)")
    return 0


def cmd_mission_status(args: argparse.Namespace) -> int:
    _print_json(_bus().mission_status(args.mission_id))
    return 0


def cmd_locks(args: argparse.Namespace) -> int:
    """Manage file locks (Design Decision #8)."""
    bus = _bus()
    if args.break_path:
        for p in args.break_path:
            ok = bus.break_lock(p)
            print(f"  {'released' if ok else 'not held'}: {p}")
        return 0
    if args.break_all:
        locks = bus.list_locks()
        for l in locks:
            bus.break_lock(l["path"])
            print(f"  released: {l['path']} (was held by {l['holder']})")
        print(f"broke {len(locks)} lock(s)")
        return 0
    # Default: list active locks
    locks = bus.list_locks()
    if not locks:
        print("(no active locks)")
        return 0
    print(f"\n{'Path':<40} {'Holder':<10} {'Task':<15} {'Expires (UTC)'}")
    print("=" * 95)
    for l in locks:
        print(f"{l['path']:<40} {l['holder']:<10} "
              f"{(l.get('task_id') or '-'):<15} {l['expires_at'][:19]}")
    print(f"\n{len(locks)} active lock(s)")
    return 0


def cmd_knowledge(args: argparse.Namespace) -> int:
    """Manage shared knowledge blackboard (Design Decision #12)."""
    bus = _bus()

    if args.post_key:
        if not args.value:
            print("error: --post requires --value")
            return 1
        ok = bus.post_knowledge(args.post_key, args.value,
                                tags=(args.tags or ""))
        print(f"  {'saved' if ok else 'failed'}: {args.post_key}")
        return 0

    if args.get:
        entry = bus.get_knowledge(args.get)
        if not entry:
            print(f"(no entry for key: {args.get})")
            return 0
        _print_json(entry)
        return 0

    if args.delete:
        ok = bus.delete_knowledge(args.delete, force=args.force)
        print(f"  {'deleted' if ok else 'not found or not owned'}: "
              f"{args.delete}")
        return 0

    if args.summary:
        text = bus.knowledge_summary(max_entries=args.limit,
                                     max_chars=args.max_chars)
        if not text:
            print("(knowledge base is empty)")
            return 0
        print(text)
        return 0

    # Default: list entries
    entries = bus.list_knowledge(pattern=(args.pattern or ""),
                                 tags=(args.tags or ""),
                                 limit=args.limit)
    if not entries:
        print("(knowledge base is empty)")
        return 0
    print(f"\n{'Key':<30} {'Source':<8} {'Tags':<15} {'Value'}")
    print("=" * 95)
    for e in entries:
        value_preview = (e["value"][:35] + "...") if len(e["value"]) > 35 else e["value"]
        print(f"{e['key']:<30} {e['source']:<8} "
              f"{(e.get('tags') or '-'):<15} {value_preview}")
    print(f"\n{len(entries)} knowledge entr{'y' if len(entries) == 1 else 'ies'}")
    return 0


# --------------------------------------------------- Phase 6: Leader coordination

def cmd_assign(args: argparse.Namespace) -> int:
    """Assign a task to the least-busy online worker."""
    from .leader import MeshLeader
    leader = MeshLeader(CLI_ID, _bus())
    files_list = [f.strip() for f in (args.files or "").split(",") if f.strip()]
    res = leader.assign_task(
        prompt=args.prompt,
        files=files_list,
        mission_id=(args.mission or ""),
        priority=args.priority,
        task_id=(args.task_id or None),
    )
    _print_json(res)
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    """Collect and process result messages."""
    from .leader import MeshLeader
    leader = MeshLeader(CLI_ID, _bus())
    results = leader.collect_results(
        timeout=args.timeout,
        mission_id=(args.mission or ""),
    )
    if not results:
        print("(no results collected)")
        return 0
    print(f"\nCollected {len(results)} result(s):\n")
    for r in results:
        status = r.get("status", "?")
        task_id = r.get("task_id", "?")
        agent = r.get("agent", "?")
        summary = (r.get("parsed") or {}).get("summary", "")[:80]
        print(f"  [{status:<8}] task={task_id} agent={agent} {summary}")
    return 0


def cmd_aggregate(args: argparse.Namespace) -> int:
    """Aggregate mission results into a summary."""
    from .leader import MeshLeader
    leader = MeshLeader(CLI_ID, _bus())
    summary = leader.aggregate_mission(args.mission_id)
    # Print a formatted summary
    print(f"\n{'='*60}")
    print(f"Mission: {summary['mission_id']}")
    print(f"Status:  {summary['status'].upper()}")
    print(f"{'='*60}")
    print(f"Tasks:   {summary['total']} total")
    print(f"         {summary['done']} done, {summary['partial']} partial, "
          f"{summary['failed']} failed, {summary['assigned']} assigned, "
          f"{summary['queued']} queued")
    if summary.get("files_changed"):
        print(f"\nFiles changed ({len(summary['files_changed'])}):")
        for f in summary["files_changed"]:
            print(f"  - {f}")
    if summary.get("key_findings"):
        print(f"\nKey findings ({len(summary['key_findings'])}):")
        for kf in summary["key_findings"]:
            print(f"  - {kf[:100]}")
    if summary.get("next_steps"):
        print(f"\nNext steps ({len(summary['next_steps'])}):")
        for ns in summary["next_steps"]:
            print(f"  - {ns[:100]}")
    return 0


def cmd_tasks(args: argparse.Namespace) -> int:
    """List task records."""
    bus = _bus()
    tasks = bus.list_tasks(
        mission_id=(args.mission or ""),
        status=(args.status or ""),
        assigned_to=(args.assigned_to or ""),
    )
    if not tasks:
        print("(no tasks found)")
        return 0
    print(f"\n{'Task ID':<14} {'Mission':<18} {'Worker':<8} {'Status':<10} "
          f"{'Priority':<8} {'Created'}")
    print("=" * 100)
    for t in tasks:
        task_id = t.get("task_id", "?")
        mission = (t.get("mission_id") or "-")[:16]
        worker = t.get("assigned_to") or "-"
        status = t.get("status", "?")
        priority = t.get("priority", 0)
        created = (t.get("created_at") or "")[:19]
        print(f"{task_id:<14} {mission:<18} {worker:<8} {status:<10} "
              f"{priority:<8} {created}")
    print(f"\n{len(tasks)} task(s)")
    return 0


def cmd_loads(args: argparse.Namespace) -> int:
    """Show worker load scores."""
    bus = _bus()
    agents = bus.list_agents()
    workers = [a for a in agents
               if a.get("role") == "worker" and a.get("status") == "online"]
    if not workers:
        print("(no online workers)")
        return 0
    print(f"\n{'Worker':<8} {'Load':<8} {'Status'}")
    print("=" * 40)
    for w in sorted(workers, key=lambda x: bus.worker_load(x["name"])):
        load = bus.worker_load(w["name"])
        print(f"{w['name']:<8} {load:<8} {w['status']}")
    return 0


def cmd_monitor(args: argparse.Namespace) -> int:
    from .monitor import MeshMonitor
    monitor = MeshMonitor(_bus())
    if args.once:
        _print_json(monitor.sweep_once())
        return 0
    try:
        asyncio.run(monitor.run_forever(interval=args.interval))
    except KeyboardInterrupt:
        pass
    return 0



def cmd_dead_letter(args: argparse.Namespace) -> int:
    """Manage the dead-letter queue (Phase 8).
    
    Messages end up here after MAX_NACK_FAILURES (default 3).
    """
    bus = _bus()

    if args.revive:
        for mid in args.revive:
            ok = bus.revive_dead_letter(mid)
            print(f"  {'revived' if ok else 'not found'}: {mid}")
        return 0

    if args.clear:
        older_than_h = args.older_than_hours if args.older_than_hours else 0
        deleted = bus.clear_dead_letters(older_than_s=older_than_h * 3600)
        remaining = bus.dead_letter_count()
        print(f"  cleared {deleted} dead-letter entr{'y' if deleted == 1 else 'ies'}")
        print(f"  remaining: {remaining}")
        return 0

    # Default: list
    entries = bus.list_dead_letters(limit=args.limit)
    if not entries:
        print("(dead-letter queue is empty)")
        return 0

    print(f"\n{'Msg ID':<14} {'To':<8} {'Type':<8} {'Failures':<8} "
          f"{'Reason':<30} {'Failed At'}")
    print("=" * 110)
    for e in entries:
        msg_id = e.get("msg_id", "?")
        to_agent = e.get("to_agent", "?")
        msg_type = e.get("msg_type", "?")
        failures = e.get("failures", 0)
        reason = (e.get("reason") or "-")[:28]
        failed_at = (e.get("failed_at") or "")[:19]
        print(f"{msg_id:<14} {to_agent:<8} {msg_type:<8} {failures:<8} "
              f"{reason:<30} {failed_at}")
    print(f"\n{len(entries)} dead-letter entr{'y' if len(entries) == 1 else 'ies'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meshctl",
        description="Qwen Mesh v2 terminal control center")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Bus stats + recent missions").set_defaults(
        func=cmd_status)
    sub.add_parser("agents", help="List registered agents").set_defaults(
        func=cmd_agents)

    p_send = sub.add_parser("send", help="Send a message to an agent")
    p_send.add_argument("--to", required=True)
    p_send.add_argument("--text", required=True)
    p_send.add_argument("--type", default="chat",
                        choices=["task", "result", "report",
                                 "control", "chat"])
    p_send.add_argument("--priority", type=int, default=0)
    p_send.add_argument("--mission", default="")
    p_send.set_defaults(func=cmd_send)

    p_read = sub.add_parser("read", help="Read an agent's inbox")
    p_read.add_argument("--agent", default=CLI_ID)
    p_read.add_argument("--limit", type=int, default=10)
    p_read.add_argument("--ack", action="store_true",
                        help="Mark messages as processed")
    p_read.set_defaults(func=cmd_read)

    p_mission = sub.add_parser("mission", help="Mission management")
    m_sub = p_mission.add_subparsers(dest="mission_cmd", required=True)

    m_run = m_sub.add_parser("run", help="Run a YAML mission")
    m_run.add_argument("mission_yaml")
    m_run.add_argument("--python-agents", default="PW1")
    m_run.add_argument("--qwen-agents", default="")
    m_run.set_defaults(func=cmd_mission_run)

    m_list = m_sub.add_parser("list", help="List missions and runs")
    m_list.add_argument("--limit", type=int, default=10)
    m_list.set_defaults(func=cmd_mission_list)

    m_status = m_sub.add_parser("status", help="Show one mission's state")
    m_status.add_argument("mission_id")
    m_status.set_defaults(func=cmd_mission_status)

    p_mon = sub.add_parser("monitor", help="Run the watchdog")
    p_mon.add_argument("--once", action="store_true")
    p_mon.add_argument("--interval", type=float, default=15.0)
    p_mon.set_defaults(func=cmd_monitor)

    p_locks = sub.add_parser("locks",
                             help="Manage file locks (Design Decision #8)")
    p_locks.add_argument("--break", dest="break_path", nargs="+", metavar="PATH",
                         help="Force-release specific lock(s)")
    p_locks.add_argument("--break-all", action="store_true",
                         help="Force-release all locks")
    p_locks.set_defaults(func=cmd_locks)

    p_know = sub.add_parser("knowledge",
                            help="Shared knowledge blackboard (Design Decision #12)")
    p_know.add_argument("--post", dest="post_key", metavar="KEY",
                        help="Post/update an entry (requires --value)")
    p_know.add_argument("--value", default="",
                        help="Value for --post")
    p_know.add_argument("--tags", default="",
                        help="Comma-separated tags for --post or filter for list")
    p_know.add_argument("--get", metavar="KEY",
                        help="Read one entry by key")
    p_know.add_argument("--delete", metavar="KEY",
                        help="Delete an entry (source-only; use --force to override)")
    p_know.add_argument("--force", action="store_true",
                        help="Force delete (leader override)")
    p_know.add_argument("--pattern", default="",
                        help="SQL LIKE pattern to filter keys (e.g. '%%auth%%')")
    p_know.add_argument("--summary", action="store_true",
                        help="Print compact summary suitable for prompt injection")
    p_know.add_argument("--limit", type=int, default=50,
                        help="Max entries for list/summary (default 50)")
    p_know.add_argument("--max-chars", type=int, default=2000,
                        help="Max chars for summary (default 2000)")
    p_know.set_defaults(func=cmd_knowledge)

    # Phase 6: Leader coordination commands
    p_assign = sub.add_parser("assign",
                              help="Assign a task to least-busy worker (Phase 6)")
    p_assign.add_argument("--prompt", required=True,
                          help="Task instruction")
    p_assign.add_argument("--files", default="",
                          help="Comma-separated file paths (lock-checked)")
    p_assign.add_argument("--mission", default="",
                          help="Mission ID")
    p_assign.add_argument("--priority", type=int, default=0,
                          help="Task priority (0-10)")
    p_assign.add_argument("--task-id", default="",
                          help="Explicit task ID (auto-generated if empty)")
    p_assign.set_defaults(func=cmd_assign)

    p_collect = sub.add_parser("collect",
                               help="Collect and process result messages (Phase 6)")
    p_collect.add_argument("--timeout", type=float, default=30.0,
                           help="Max seconds to wait for results (default 30)")
    p_collect.add_argument("--mission", default="",
                           help="Mission ID filter")
    p_collect.set_defaults(func=cmd_collect)

    p_aggregate = sub.add_parser("aggregate",
                                 help="Aggregate mission results (Phase 6)")
    p_aggregate.add_argument("mission_id",
                             help="Mission ID to aggregate")
    p_aggregate.set_defaults(func=cmd_aggregate)

    p_tasks = sub.add_parser("tasks",
                             help="List task records (Phase 6)")
    p_tasks.add_argument("--mission", default="",
                         help="Filter by mission ID")
    p_tasks.add_argument("--status", default="",
                         help="Filter by status (assigned/queued/done/partial/failed)")
    p_tasks.add_argument("--assigned-to", default="",
                         help="Filter by worker")
    p_tasks.set_defaults(func=cmd_tasks)

    p_loads = sub.add_parser("loads",
                             help="Show worker load scores (Phase 6)")
    p_loads.set_defaults(func=cmd_loads)

    # Phase 8: Dead-letter queue management
    p_dl = sub.add_parser("dead-letter",
                          help="Dead-letter queue (Phase 8 - failed messages)")
    p_dl.add_argument("--revive", dest="revive", nargs="+", metavar="MSG_ID",
                      help="Revive specific message(s) from dead-letter queue")
    p_dl.add_argument("--clear", action="store_true",
                      help="Clear old dead-letter entries")
    p_dl.add_argument("--older-than-hours", type=int, default=24,
                      help="Only clear entries older than N hours (default 24, "
                           "use 0 to clear all)")
    p_dl.add_argument("--limit", type=int, default=50,
                      help="Max entries to list (default 50)")
    p_dl.set_defaults(func=cmd_dead_letter)

    p_logs = sub.add_parser("logs",
                            help="CDP-based log aggregator (Phase 8)")
    p_logs.add_argument("--agents", default="",
                        help="Comma-separated agent IDs (default: all)")
    p_logs.add_argument("--tail", action="store_true",
                        help="Print last N lines of log file and exit")
    p_logs.add_argument("--lines", type=int, default=50,
                        help="Number of lines for --tail (default 50)")
    p_logs.add_argument("--clear", action="store_true",
                        help="Clear the aggregated log file and exit")
    p_logs.set_defaults(func=_cmd_logs_dispatch)

    p_dash = sub.add_parser("dashboard",
                            help="Terminal status panel (Phase 8)")
    p_dash.add_argument("--refresh", type=float, default=5.0,
                        help="Refresh interval in seconds (default 5.0)")
    p_dash.add_argument("--once", action="store_true",
                        help="Print once and exit (no refresh loop)")
    p_dash.add_argument("--no-color", action="store_true",
                        help="Disable ANSI color output")
    p_dash.set_defaults(func=_cmd_dashboard_dispatch)

    return parser


def _cmd_logs_dispatch(args):
    """Bridge meshctl to the log_aggregator module."""
    from .log_aggregator import cmd_logs
    return cmd_logs(args)


def _cmd_dashboard_dispatch(args):
    """Bridge meshctl to the status_panel module."""
    from .status_panel import cmd_dashboard
    return cmd_dashboard(args)


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
