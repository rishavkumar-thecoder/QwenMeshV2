"""Worker Status Panel - Terminal-based monitoring dashboard for Qwen Mesh.

Displays real-time status of all agents, queue depths, task progress,
and recent activity in a formatted terminal view.

Usage:
    python -m qwenmesh.status_panel
    python -m qwenmesh.status_panel --refresh 5
    python -m qwenmesh.status_panel --once

Or via meshctl:
    python -m qwenmesh.meshctl dashboard
    python -m qwenmesh.meshctl dashboard --refresh 5
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .config import DB_PATH
from .mesh_bus import MessageBus

CTRL_ID = "CTRL"


def _parse_timestamp(ts: str | None) -> datetime | None:
    """Parse ISO timestamp to datetime."""
    if not ts:
        return None
    try:
        return datetime.strptime(
            ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _format_age(dt: datetime | None) -> str:
    """Format datetime as human-readable age (e.g., '2m ago', '1h ago')."""
    if not dt:
        return "never"
    now = datetime.now(timezone.utc)
    delta = now - dt
    seconds = int(delta.total_seconds())
    
    if seconds < 0:
        return "future"
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _load_bar(value: int, max_value: int = 10, width: int = 10) -> str:
    """Generate ASCII load bar."""
    if max_value <= 0:
        return "[          ]"
    filled = min(int((value / max_value) * width), width)
    return "[" + "#" * filled + " " * (width - filled) + "]"


def _status_color(status: str) -> str:
    """Return ANSI color code for status."""
    colors = {
        "online": "\033[92m",   # Green
        "offline": "\033[91m",  # Red
        "busy": "\033[93m",     # Yellow
    }
    return colors.get(status, "\033[0m")


def _reset_color() -> str:
    """Reset ANSI color."""
    return "\033[0m"


def render_dashboard(bus: MessageBus, use_color: bool = True) -> str:
    """Render the complete dashboard as a string."""
    lines = []
    
    # Header
    lines.append("=" * 100)
    lines.append(f"  QWEN MESH STATUS PANEL  |  DB: {bus.db_path}  |  "
                f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("=" * 100)
    lines.append("")
    
    # Agent Status Section
    lines.append("AGENT STATUS")
    lines.append("-" * 100)
    lines.append(f"{'Agent':<8} {'Role':<10} {'Kind':<8} {'Status':<12} "
                f"{'Last Seen':<12} {'Current Task':<15} {'Queue':<15} {'Load'}")
    lines.append("-" * 100)
    
    agents = bus.list_agents()
    if not agents:
        lines.append("  (no agents registered)")
    else:
        for agent in agents:
            name = agent.get('name', '?')
            role = agent.get('role', '?')
            kind = agent.get('kind', '?')
            status = agent.get('status', 'offline')
            last_seen_dt = _parse_timestamp(agent.get('last_seen'))
            last_seen = _format_age(last_seen_dt)
            current_task = agent.get('current_task') or '-'
            
            # Calculate queue depth
            queue_depth = bus.worker_load(name)
            
            # Load bar
            load_bar = _load_bar(queue_depth, max_value=5, width=10)
            
            # Color coding
            if use_color:
                status_colored = f"{_status_color(status)}{status}{_reset_color()}"
                if status == "offline" and last_seen_dt:
                    age_seconds = (datetime.now(timezone.utc) - last_seen_dt).total_seconds()
                    if age_seconds > 90:
                        status_colored = f"{_status_color(status)}{status} (STALE){_reset_color()}"
            else:
                status_colored = status
                if status == "offline" and last_seen_dt:
                    age_seconds = (datetime.now(timezone.utc) - last_seen_dt).total_seconds()
                    if age_seconds > 90:
                        status_colored = f"{status} (STALE)"
            
            lines.append(
                f"{name:<8} {role:<10} {kind:<8} {status_colored:<20} "
                f"{last_seen:<12} {current_task:<15} {queue_depth:<15} {load_bar}"
            )
    
    lines.append("")
    
    # Task Queue Section
    lines.append("TASK QUEUE")
    lines.append("-" * 100)
    
    # Get pending tasks
    pending_tasks = bus.list_tasks(status="pending")
    assigned_tasks = bus.list_tasks(status="assigned")
    
    lines.append(f"  Pending:  {len(pending_tasks)}")
    lines.append(f"  Assigned: {len(assigned_tasks)}")
    
    if pending_tasks:
        lines.append("")
        lines.append(f"  {'Task ID':<14} {'Mission':<18} {'Assigned To':<12} {'Priority':<8}")
        lines.append("  " + "-" * 55)
        for task in pending_tasks[:10]:  # Show first 10
            task_id = task.get("task_id", "?")[:12]
            mission = (task.get("mission_id") or "-")[:16]
            assigned = (task.get("assigned_to") or "-")[:10]
            priority = task.get("priority", 0)
            lines.append(f"  {task_id:<14} {mission:<18} {assigned:<12} {priority:<8}")
        if len(pending_tasks) > 10:
            lines.append(f"  ... and {len(pending_tasks) - 10} more")
    
    lines.append("")
    
    # Queue Depth Visualization (per-agent breakdown)
    lines.append("QUEUE DEPTH PER AGENT")
    lines.append("-" * 100)
    
    if not agents:
        lines.append("  (no agents registered)")
    else:
        lines.append(f"  {'Agent':<8} {'Pending':<10} {'Delivered':<10} {'Acked':<10} {'Total':<8} {'Visual'}")
        lines.append("  " + "-" * 80)
        for agent in agents:
            name = agent.get('name', '?')
            # Get queue breakdown from messages table
            with closing(bus._connect()) as conn:
                pending_row = conn.execute(
                    "SELECT COUNT(*) AS n FROM messages "
                    "WHERE to_agent=? AND status='pending'", (name,)
                ).fetchone()
                delivered_row = conn.execute(
                    "SELECT COUNT(*) AS n FROM messages "
                    "WHERE to_agent=? AND status='delivered'", (name,)
                ).fetchone()
                acked_row = conn.execute(
                    "SELECT COUNT(*) AS n FROM messages "
                    "WHERE to_agent=? AND status='acked'", (name,)
                ).fetchone()
            pending = pending_row["n"] if pending_row else 0
            delivered = delivered_row["n"] if delivered_row else 0
            acked = acked_row["n"] if acked_row else 0
            total = pending + delivered
            bar = _load_bar(total, max_value=5, width=10)
            lines.append(
                f"  {name:<8} {pending:<10} {delivered:<10} {acked:<10} {total:<8} {bar}"
            )
    
    lines.append("")
    
    # Recent Activity Section
    lines.append("RECENT ACTIVITY")
    lines.append("-" * 100)
    
    # Get recent messages (use closing() to prevent connection leaks in refresh loop)
    with closing(bus._connect()) as conn:
        recent = conn.execute(
            "SELECT msg_id, from_agent, to_agent, msg_type, status, created_at "
            "FROM messages ORDER BY id DESC LIMIT 5"
        ).fetchall()
    
    if not recent:
        lines.append("  (no recent activity)")
    else:
        for msg in recent:
            msg_id = msg["msg_id"][:10]
            from_agent = msg["from_agent"]
            to_agent = msg["to_agent"]
            msg_type = msg["msg_type"]
            status = msg["status"]
            created_dt = _parse_timestamp(msg["created_at"])
            created = _format_age(created_dt)
            
            lines.append(
                f"  [{created:<10}] {from_agent:<6} → {to_agent:<6} "
                f"{msg_type:<10} {status:<10} {msg_id}"
            )
    
    lines.append("")
    
    # Mission Summary Section
    lines.append("ACTIVE MISSIONS")
    lines.append("-" * 100)
    
    with closing(bus._connect()) as conn:
        missions = conn.execute(
            "SELECT mission_id, goal, status, created_at, updated_at "
            "FROM missions WHERE status='running' ORDER BY updated_at DESC LIMIT 3"
        ).fetchall()
    
    if not missions:
        lines.append("  (no active missions)")
    else:
        for mission in missions:
            mission_id = mission["mission_id"]
            goal = (mission["goal"] or "-")[:50]
            status = mission["status"]
            updated_dt = _parse_timestamp(mission["updated_at"])
            updated = _format_age(updated_dt)
            
            # Count tasks for this mission
            mission_tasks = bus.list_tasks(mission_id=mission_id)
            done = sum(1 for t in mission_tasks if t.get("status") == "done")
            total = len(mission_tasks)
            
            lines.append(f"  {mission_id}: {goal}")
            lines.append(f"    Status: {status}  |  Progress: {done}/{total} tasks  |  Updated: {updated}")
    
    lines.append("")
    lines.append("=" * 100)
    
    return "\n".join(lines)


def cmd_dashboard(args: argparse.Namespace) -> int:
    """CLI entry point for the dashboard."""
    bus = MessageBus(CTRL_ID)
    use_color = not args.no_color
    
    if args.once:
        print(render_dashboard(bus, use_color=use_color))
        return 0
    
    # Continuous refresh mode
    try:
        while True:
            # Clear screen (cross-platform)
            if os.name == 'nt':
                os.system('cls')
            else:
                os.system('clear')
            
            print(render_dashboard(bus, use_color=use_color))
            print(f"\nRefreshing every {args.refresh}s... (Ctrl+C to exit)")
            time.sleep(args.refresh)
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="status_panel",
        description="Qwen Mesh terminal status panel")
    parser.add_argument(
        "--refresh", type=float, default=5.0,
        help="Refresh interval in seconds (default 5.0)")
    parser.add_argument(
        "--once", action="store_true",
        help="Print once and exit (no refresh loop)")
    parser.add_argument(
        "--no-color", action="store_true",
        help="Disable ANSI color output")
    parser.set_defaults(func=cmd_dashboard)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
