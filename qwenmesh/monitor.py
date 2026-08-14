"""Mesh Monitor - watchdog for the Qwen Mesh v2 bus.

Periodically sweeps the shared bus database and:
  1. Re-queues messages stuck in 'delivered' when the target agent is
     still alive (agent crashed mid-processing -> automatic retry).
  2. Marks agents offline when their heartbeat goes stale.
  3. Reports missions stuck in 'running'.

Run:  python -m qwenmesh.monitor [--interval 15] [--once]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import closing
from datetime import datetime, timezone

from .logger import get_logger
from .mesh_bus import MessageBus

log = get_logger("monitor")

STALE_DELIVERED_S = 120   # delivered but unacked for 2+ minutes
STALE_AGENT_S = 90        # no heartbeat for 90s -> offline
STALE_MISSION_S = 1800    # mission 'running' with no updates for 30 min


class MeshMonitor:
    def __init__(self, bus: MessageBus) -> None:
        self.bus = bus

    def sweep_once(self) -> dict:
        """One watchdog pass. Returns a summary dict."""
        summary = self.bus.sweep_stale(
            stale_delivered_s=STALE_DELIVERED_S,
            stale_agent_s=STALE_AGENT_S)
        summary["stuck_missions"] = self._stuck_missions()
        
        # Phase 8: Graceful degradation - check for reassigned tasks
        reassigned = self.bus.reassign_offline_agent_tasks()
        summary["reassigned_tasks"] = reassigned
        
        if summary["requeued"]:
            log.warning("re-queued stuck messages: %s", summary["requeued"])
        if summary["offline"]:
            log.warning("agents went offline: %s", summary["offline"])
        if reassigned:
            log.info("reassigned %d task%s from offline agents",
                    len(reassigned), "s" if len(reassigned) != 1 else "")
            for task in reassigned:
                log.info("  task %s (mission %s) was assigned to %s",
                        task.get("task_id") or task["msg_id"],
                        task.get("mission_id") or "none",
                        task["original_to_agent"])
        if summary["stuck_missions"]:
            log.warning("missions stuck running: %s",
                        summary["stuck_missions"])
        return summary

    def _stuck_missions(self) -> list[str]:
        now = datetime.now(timezone.utc)
        stuck = []
        with closing(self.bus._connect()) as conn:
            rows = conn.execute(
                "SELECT mission_id, updated_at FROM missions "
                "WHERE status='running'").fetchall()
        for r in rows:
            try:
                upd = datetime.strptime(
                    r["updated_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(
                        tzinfo=timezone.utc)
            except (ValueError, TypeError):
                continue
            if (now - upd).total_seconds() > STALE_MISSION_S:
                stuck.append(r["mission_id"])
        return stuck

    async def run_forever(self, interval: float = 15.0) -> None:
        log.info("monitor sweeping every %.0fs", interval)
        try:
            while True:
                self.sweep_once()
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            log.info("monitor cancelled")
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Qwen Mesh v2 watchdog")
    parser.add_argument("--interval", type=float, default=15.0)
    parser.add_argument("--once", action="store_true",
                        help="Run a single sweep and exit")
    args = parser.parse_args()
    monitor = MeshMonitor(MessageBus("MONITOR"))
    if args.once:
        print(json.dumps(monitor.sweep_once(), indent=2))
        return 0
    try:
        asyncio.run(monitor.run_forever(interval=args.interval))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
