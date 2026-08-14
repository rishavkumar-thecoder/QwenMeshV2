"""Python Agent - deterministic worker for Qwen Mesh v2.

Polls the mesh bus for tasks, executes them by calling MCP tools
(currently desktop_commander), and reports results back over the bus.
No LLM involved: fast, reliable, repeatable.

Task payload protocol (JSON in the bus message):
    {
      "task_id":  "t1",
      "action":   "tool" | "read_file" | "write_file" |
                  "run_command" | "list_directory" | "echo",
      "server":   "desktop_commander",        # for action=tool
      "tool":     "read_file",                # for action=tool
      "args":     { ... tool arguments ... },
      "report_to": "C",                       # optional, defaults to sender
      "mission_id": "..."                     # optional
    }

Result payload posted back to report_to with msg_type="result":
    {"task_id", "status": "done"|"error", "result": "...",
     "agent": "<id>", "mission_id": "..."}

Run:  python -m qwenmesh.python_agent --agent-id PW1 [--once]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from .config import DEFAULT_MCP_SERVERS
from .logger import get_logger
from .mcp_manager import MCPManager
from .mesh_bus import MessageBus

log = get_logger("python_agent")


# Shortcut actions -> (mcp server, tool name). Args pass through as-is.
SHORTCUTS = {
    "read_file": ("desktop_commander", "read_file"),
    "write_file": ("desktop_commander", "write_file"),
    "list_directory": ("desktop_commander", "list_directory"),
    "run_command": ("desktop_commander", "start_process"),
}


class PythonAgent:
    """Executes deterministic mesh tasks via MCP tool calls."""

    def __init__(
        self,
        agent_id: str,
        bus: MessageBus | None = None,
        mcp_servers: tuple[str, ...] = ("desktop_commander",),
    ) -> None:
        self.agent_id = agent_id.upper()
        self.bus = bus or MessageBus(self.agent_id)
        self.mcp = MCPManager()
        self.mcp_servers = mcp_servers
        self._started = False

    async def start(self) -> None:
        if self._started:
            return
        for name in self.mcp_servers:
            if name in DEFAULT_MCP_SERVERS:
                await self.mcp.spawn_default(name)
            else:
                raise KeyError(f"Unknown MCP server '{name}'")
        self.bus.register(role="worker", kind="python")
        self._started = True
        log.info("PythonAgent %s ready (servers: %s)",
                 self.agent_id, ", ".join(self.mcp_servers))

    async def stop(self) -> None:
        await self.mcp.shutdown_all()
        self._started = False

    async def execute_task(self, task: dict) -> dict:
        """Run one parsed task dict; return the result payload dict."""
        action = task.get("action", "")
        args = task.get("args") or {}
        try:
            if action == "echo":
                result = args.get("text", "")
            elif action == "tool":
                server = task.get("server", "desktop_commander")
                tool = task.get("tool", "")
                self._prepare_write(tool, args)
                result = await self.mcp.call_tool(server, tool, args)
            elif action in SHORTCUTS:
                server, tool = SHORTCUTS[action]
                self._prepare_write(tool, args)
                result = await self.mcp.call_tool(server, tool, args)
            else:
                raise ValueError(f"unknown action '{action}'")
            return {"status": "done", "result": result}
        except Exception as exc:  # noqa: BLE001
            log.warning("task failed: %s", exc)
            return {"status": "error", "result": str(exc)}

    @staticmethod
    def _prepare_write(tool: str, args: dict) -> None:
        """desktop_commander write_file needs the parent dir to exist."""
        if tool == "write_file" and args.get("path"):
            from pathlib import Path
            Path(args["path"]).parent.mkdir(parents=True, exist_ok=True)

    async def _handle_message(self, msg: dict) -> None:
        try:
            task = json.loads(msg["payload"])
        except (json.JSONDecodeError, KeyError) as exc:
            log.warning("bad payload in %s: %s", msg.get("msg_id"), exc)
            self.bus.ack(msg["msg_id"])
            return

        outcome = await self.execute_task(task)
        report_to = task.get("report_to") or msg["from_agent"]
        result_payload = {
            "task_id": task.get("task_id", msg["msg_id"]),
            "mission_id": task.get("mission_id") or msg.get("mission_id"),
            "agent": self.agent_id,
            **outcome,
        }
        # Truncate very large tool outputs so the bus stays light.
        if len(result_payload["result"]) > 20000:
            result_payload["result"] = result_payload["result"][:20000] + \
                "\n...[truncated]"
        self.bus.send(
            report_to,
            json.dumps(result_payload),
            msg_type="result",
            mission_id=result_payload.get("mission_id"),
        )
        self.bus.ack(msg["msg_id"])
        log.info("task %s -> %s reported to %s",
                 result_payload["task_id"], outcome["status"], report_to)

    async def run_once(self) -> int:
        """Process all currently pending messages. Returns count."""
        msgs = self.bus.receive(limit=10)
        for msg in msgs:
            await self._handle_message(msg)
        return len(msgs)

    async def run_forever(self, poll_interval: float = 2.0) -> None:
        # Design Decision #11: event-driven polling via file watcher.
        from .watcher import BusEventWaiter
        waiter = BusEventWaiter(self.bus.db_path)
        await waiter.start()
        mode = "watchdog" if waiter.using_watchdog else "fallback poll"
        log.info("PythonAgent %s running (%s, max-wait %.1fs)",
                 self.agent_id, mode, poll_interval)
        try:
            while True:
                if await self.run_once() == 0:
                    self.bus.heartbeat()
                    # Design Decision #11: wake on DB change or timeout
                    await waiter.wait(timeout=poll_interval)
        except asyncio.CancelledError:
            log.info("PythonAgent %s cancelled", self.agent_id)
            raise
        finally:
            await waiter.stop()


async def _amain(args: argparse.Namespace) -> int:
    agent = PythonAgent(args.agent_id)
    await agent.start()
    try:
        if args.once:
            count = await agent.run_once()
            print(f"processed {count} message(s)")
        else:
            await agent.run_forever(poll_interval=args.poll)
    finally:
        await agent.stop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Qwen Mesh v2 deterministic Python worker")
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--once", action="store_true",
                        help="Drain inbox once and exit")
    parser.add_argument("--poll", type=float, default=2.0,
                        help="Poll interval seconds (default 2.0)")
    args = parser.parse_args()
    return asyncio.run(_amain(args))


if __name__ == "__main__":
    sys.exit(main())
