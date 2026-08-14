"""CDP-based Log Aggregator - Phase 8 Monitoring Dashboard.

Collects console logs, network errors, and JS exceptions from all running
Qwen agents via Chrome DevTools Protocol (CDP) and writes them to a single
unified log stream.

This solves the problem of having to open 6 separate Electron DevTools
panels to debug a multi-agent mission.

Usage:
    # Attach to all running agents and stream logs to data/logs/mesh_agents.log
    python -m qwenmesh.log_aggregator

    # Or use meshctl:
    python -m qwenmesh.meshctl logs --tail
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import DATA_DIR
from .logger import get_logger
from .qwen_agent import (
    CdpClient, CdpError, cdp_targets, find_chat_target, load_agents,
    QwenAgentSpec
)

LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
DEFAULT_LOG_FILE = LOG_DIR / "mesh_agents.log"

log = get_logger("log_aggregator")


class LogAggregator:
    """Centralized log collector for multiple Qwen agents.
    
    Connects to each agent's CDP WebSocket, enables the Runtime and Log
    domains, and routes incoming events to a rotating log file.
    """

    def __init__(self, log_file: Path | None = None):
        self.log_file = log_file or DEFAULT_LOG_FILE
        
        # Set up the aggregator's own logger (writes to file + stdout)
        self.logger = logging.getLogger("MeshLogAggregator")
        self.logger.setLevel(logging.INFO)
        self.logger.handlers = []  # clear any existing handlers
        
        # Rotating file handler: 5MB per file, keep 3 backups
        fh = RotatingFileHandler(
            self.log_file, maxBytes=5*1024*1024, backupCount=3,
            encoding="utf-8"
        )
        formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] [%(agent)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        fh.setFormatter(formatter)
        self.logger.addHandler(fh)
        
        # Also stream to stdout for interactive use
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(formatter)
        self.logger.addHandler(sh)

        self._clients: dict[str, CdpClient] = {}
        self._active = False

    async def attach_agent(self, spec: QwenAgentSpec) -> bool:
        """Connect to an agent's CDP and start collecting logs."""
        agent_id = spec.name
        if agent_id in self._clients:
            return True
            
        try:
            targets = await cdp_targets(spec.port, timeout=5.0)
            target = find_chat_target(targets)
            
            cdp = CdpClient(spec.port, timeout=30.0)
            import websockets
            cdp._ws = await websockets.connect(
                target["webSocketDebuggerUrl"], max_size=50 * 1024 * 1024)
            cdp._reader_task = asyncio.create_task(cdp._reader())
            
            # Hook into events
            cdp.on_event(lambda msg: self._handle_cdp_event(agent_id, msg))
            
            # Enable CDP domains for logging
            await cdp.send("Runtime.enable")
            await cdp.send("Log.enable")
            
            self._clients[agent_id] = cdp
            log.info("Attached log aggregator to agent %s (port %d)",
                     agent_id, spec.port)
            return True
        except Exception as e:
            log.warning("Failed to attach to agent %s: %s", agent_id, e)
            return False

    async def detach_agent(self, agent_id: str):
        """Disconnect from an agent's CDP."""
        cdp = self._clients.pop(agent_id, None)
        if cdp:
            try:
                await cdp.close()
            except Exception:
                pass
            log.info("Detached log aggregator from agent %s", agent_id)

    def _handle_cdp_event(self, agent_id: str, msg: dict):
        """Route a CDP event to the appropriate log level."""
        method = msg.get("method")
        params = msg.get("params", {})
        extra = {"agent": agent_id}
        
        if method == "Runtime.consoleAPICalled":
            self._handle_console(agent_id, params, extra)
        elif method == "Runtime.exceptionThrown":
            self._handle_exception(agent_id, params, extra)
        elif method == "Log.entryAdded":
            self._handle_log_entry(agent_id, params, extra)

    def _handle_console(self, agent_id: str, params: dict, extra: dict):
        """Process Runtime.consoleAPICalled events."""
        args = params.get("args", [])
        text_parts = []
        for arg in args:
            val = arg.get("value")
            if val is None:
                val = arg.get("description", str(arg.get("type", "")))
            text_parts.append(str(val))
        text = " ".join(text_parts)
        level = params.get("type", "log")  # log, warning, error, info, debug
        
        if level in ("error", "assert"):
            self.logger.error(text, extra=extra)
        elif level == "warning":
            self.logger.warning(text, extra=extra)
        else:
            self.logger.info(text, extra=extra)

    def _handle_exception(self, agent_id: str, params: dict, extra: dict):
        """Process Runtime.exceptionThrown events."""
        details = params.get("exceptionDetails", {})
        text = details.get("text", "Uncaught Exception")
        exception = details.get("exception", {})
        desc = exception.get("description", "")
        if desc:
            text = f"{text}: {desc}"
        self.logger.error(f"EXCEPTION: {text}", extra=extra)

    def _handle_log_entry(self, agent_id: str, params: dict, extra: dict):
        """Process Log.entryAdded events (browser-level logs)."""
        entry = params.get("entry", {})
        level = entry.get("level", "info").lower()
        text = entry.get("text", "")
        source = entry.get("source", "")
        
        if level == "error":
            self.logger.error(f"[{source}] {text}", extra=extra)
        elif level == "warning":
            self.logger.warning(f"[{source}] {text}", extra=extra)
        else:
            self.logger.info(f"[{source}] {text}", extra=extra)

    async def close_all(self):
        """Disconnect from all agents."""
        for agent_id in list(self._clients.keys()):
            await self.detach_agent(agent_id)
        self._active = False

    async def run_all_agents(self, poll_interval: float = 30.0):
        """Attach to all known agents and keep running.
        
        Periodically re-scans for new agents that might have started.
        """
        self._active = True
        while self._active:
            agents = load_agents()
            for spec in agents.values():
                if spec.name not in self._clients:
                    await self.attach_agent(spec)
            
            # Check for dead connections
            for agent_id in list(self._clients.keys()):
                cdp = self._clients[agent_id]
                if cdp._ws is None or cdp._ws.closed:
                    log.warning("Lost connection to agent %s; detaching",
                                agent_id)
                    await self.detach_agent(agent_id)
            
            try:
                await asyncio.sleep(poll_interval)
            except asyncio.CancelledError:
                break
        
        await self.close_all()

    async def run_specific_agents(self, agent_ids: list[str],
                                  poll_interval: float = 30.0):
        """Attach only to a specific list of agents."""
        self._active = True
        agents = load_agents()
        while self._active:
            for aid in agent_ids:
                aid = aid.strip().upper()
                if aid in agents and aid not in self._clients:
                    await self.attach_agent(agents[aid])
            
            for agent_id in list(self._clients.keys()):
                cdp = self._clients[agent_id]
                if cdp._ws is None or cdp._ws.closed:
                    await self.detach_agent(agent_id)
            
            try:
                await asyncio.sleep(poll_interval)
            except asyncio.CancelledError:
                break
        
        await self.close_all()


def cmd_logs(args):
    """CLI entry point for `meshctl logs`."""
    agg = LogAggregator()
    
    if args.tail:
        # Just print the last N lines of the log file and exit
        if not DEFAULT_LOG_FILE.exists():
            print("(no log file found)")
            return 0
        lines = DEFAULT_LOG_FILE.read_text(encoding="utf-8").splitlines()
        for line in lines[-args.lines:]:
            print(line)
        return 0
    
    if args.clear:
        if DEFAULT_LOG_FILE.exists():
            DEFAULT_LOG_FILE.unlink()
            print("log file cleared")
        else:
            print("(no log file to clear)")
        return 0

    # Stream mode
    agents_filter = [a.strip().upper() for a in (args.agents or "").split(",") if a.strip()]
    
    print(f"Starting CDP log aggregator... (writing to {DEFAULT_LOG_FILE})")
    print("Press Ctrl+C to stop.\n")
    
    try:
        if agents_filter:
            asyncio.run(agg.run_specific_agents(agents_filter))
        else:
            asyncio.run(agg.run_all_agents())
    except KeyboardInterrupt:
        print("\nStopping log aggregator...")
    return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(
        description="CDP-based log aggregator for Qwen Mesh agents")
    parser.add_argument("--agents", default="",
                        help="Comma-separated agent IDs (default: all)")
    parser.add_argument("--tail", action="store_true",
                        help="Print last N lines of log file and exit")
    parser.add_argument("--lines", type=int, default=50,
                        help="Number of lines for --tail (default 50)")
    parser.add_argument("--clear", action="store_true",
                        help="Clear the log file and exit")
    args = parser.parse_args()
    sys.exit(cmd_logs(args))
