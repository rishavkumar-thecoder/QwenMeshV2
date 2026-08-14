"""Mission Controller - YAML mission definitions with DAG scheduling.

Loads a mission YAML, resolves subtask dependencies, dispatches each
subtask to the right agent over the mesh bus, collects results, and
writes a mission report.

Routing rules:
  - type: deterministic -> a Python worker from the python_agents pool
  - type: reasoning     -> a Qwen agent (requires the qwen bridge;
                           until then such tasks are marked 'skipped')

Mission YAML shape:
    name: "Sample"
    objective: "What success looks like"
    timeout_seconds: 300          # optional, default 300
    failure_policy:               # optional
      max_retries: 2              # default 2
    subtasks:
      - id: t1
        type: deterministic
        action: write_file        # python_agent action or action=tool
        args: {path: "...", content: "..."}
        agent: PW1                # optional; else round-robin pool
        depends_on: []            # optional
      - id: t2
        type: reasoning
        agent: A
        prompt: "..."
        depends_on: [t1]

Run:  python -m qwenmesh.mission_controller missions/sample.yaml
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

from .config import DATA_DIR, MISSIONS_DIR, PROJECT_ROOT
from .logger import get_logger
from .mesh_bus import MessageBus

log = get_logger("mission_controller")

CONTROLLER_ID = "CTRL"


@dataclass
class TaskSpec:
    id: str
    type: str = "deterministic"       # deterministic | reasoning
    action: str = ""                  # python_agent action
    args: dict = field(default_factory=dict)
    server: str = "desktop_commander"
    tool: str = ""
    agent: str = ""                   # explicit target; empty = auto
    prompt: str = ""                  # for reasoning tasks
    depends_on: list[str] = field(default_factory=list)


@dataclass
class MissionSpec:
    name: str
    objective: str
    timeout_seconds: int = 300
    max_retries: int = 2
    subtasks: list[TaskSpec] = field(default_factory=list)
    source_file: str = ""


_TOKENS = {
    "{{PROJECT_ROOT}}": str(PROJECT_ROOT),
    "{{DATA_DIR}}": str(DATA_DIR),
    "{{MISSIONS_DIR}}": str(MISSIONS_DIR),
}


def _expand_tokens(value):
    """Recursively substitute path tokens inside mission YAML values."""
    if isinstance(value, str):
        for token, repl in _TOKENS.items():
            value = value.replace(token, repl)
        return value
    if isinstance(value, dict):
        return {k: _expand_tokens(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_tokens(v) for v in value]
    return value


def load_mission(path: Path | str) -> MissionSpec:
    """Parse and validate a mission YAML file."""
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("mission YAML must be a mapping")
    raw = _expand_tokens(raw)
    policy = raw.get("failure_policy") or {}
    tasks: list[TaskSpec] = []
    for t in raw.get("subtasks") or []:
        tasks.append(TaskSpec(
            id=str(t["id"]),
            type=t.get("type", "deterministic"),
            action=t.get("action", ""),
            args=t.get("args") or {},
            server=t.get("server", "desktop_commander"),
            tool=t.get("tool", ""),
            agent=str(t.get("agent", "") or "").upper(),
            prompt=t.get("prompt", ""),
            depends_on=[str(d) for d in (t.get("depends_on") or [])],
        ))
    spec = MissionSpec(
        name=raw.get("name", path.stem),
        objective=raw.get("objective", ""),
        timeout_seconds=int(raw.get("timeout_seconds", 300)),
        max_retries=int(policy.get("max_retries", 2)),
        subtasks=tasks,
        source_file=str(path),
    )
    _validate(spec)
    return spec


def _validate(spec: MissionSpec) -> None:
    ids = [t.id for t in spec.subtasks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate subtask ids in mission")
    known = set(ids)
    for t in spec.subtasks:
        for dep in t.depends_on:
            if dep not in known:
                raise ValueError(f"task '{t.id}' depends on unknown '{dep}'")
    # Kahn's algorithm for cycle detection
    indeg = {t.id: len(t.depends_on) for t in spec.subtasks}
    children: dict[str, list[str]] = {i: [] for i in ids}
    for t in spec.subtasks:
        for dep in t.depends_on:
            children[dep].append(t.id)
    queue = [i for i, d in indeg.items() if d == 0]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for child in children[node]:
            indeg[child] -= 1
            if indeg[child] == 0:
                queue.append(child)
    if seen != len(ids):
        raise ValueError("mission dependency cycle detected")


class MissionController:
    """Drives one mission: dispatch tasks over the bus, collect results."""

    def __init__(
        self,
        spec: MissionSpec,
        bus: MessageBus,
        python_agents: list[str],
        qwen_agents: list[str] | None = None,
    ) -> None:
        self.spec = spec
        self.bus = bus
        self.python_agents = [a.upper() for a in python_agents]
        self.qwen_agents = [a.upper() for a in (qwen_agents or [])]
        self.mission_id = datetime.now().strftime("m_%Y%m%d_%H%M%S")
        self.status: dict[str, dict] = {
            t.id: {"status": "pending", "retries": 0, "result": None}
            for t in spec.subtasks
        }
        self._rr_index = 0

    def _by_id(self, task_id: str) -> TaskSpec:
        for t in self.spec.subtasks:
            if t.id == task_id:
                return t
        raise KeyError(task_id)

    def _pick_agent(self, task: TaskSpec) -> tuple[str, str] | None:
        """Return (agent_id, kind) for a task, or None if unservable."""
        if task.type == "reasoning":
            if task.agent and task.agent in self.qwen_agents:
                return task.agent, "qwen"
            if self.qwen_agents:
                return self.qwen_agents[0], "qwen"
            return None
        if task.agent and task.agent in self.python_agents:
            return task.agent, "python"
        if self.python_agents:
            agent = self.python_agents[self._rr_index % len(self.python_agents)]
            self._rr_index += 1
            return agent, "python"
        return None

    def _dispatch(self, task: TaskSpec) -> None:
        target, kind = self._pick_agent(task) or (None, None)
        if target is None:
            self.status[task.id]["status"] = "skipped"
            self.status[task.id]["result"] = (
                f"no agent available for type={task.type}")
            log.warning("task %s skipped (no agent)", task.id)
            return
        if kind == "python":
            payload = {
                "task_id": task.id,
                "action": task.action or "tool",
                "server": task.server,
                "tool": task.tool,
                "args": task.args,
                "report_to": self.bus.agent_id,
                "mission_id": self.mission_id,
            }
        else:
            payload = {
                "task_id": task.id,
                "prompt": task.prompt,
                "report_to": self.bus.agent_id,
                "mission_id": self.mission_id,
            }
        self.bus.send(target, json.dumps(payload), msg_type="task",
                      mission_id=self.mission_id)
        self.status[task.id]["status"] = "running"
        self.status[task.id]["agent"] = target
        log.info("dispatched %s -> %s (%s)", task.id, target, kind)

    def _ready_tasks(self) -> list[TaskSpec]:
        ready = []
        for t in self.spec.subtasks:
            st = self.status[t.id]
            if st["status"] != "pending":
                continue
            deps_ok = all(
                self.status[d]["status"] in ("done", "skipped")
                for d in t.depends_on)
            deps_failed = any(
                self.status[d]["status"] == "failed"
                for d in t.depends_on)
            if deps_failed:
                st["status"] = "failed"
                st["result"] = "dependency failed"
            elif deps_ok:
                ready.append(t)
        return ready

    async def run(self, poll_interval: float = 1.0) -> dict:
        self.bus.register(role="leader", kind="controller")
        self.bus.create_mission(self.mission_id, self.spec.objective)
        deadline = time.monotonic() + self.spec.timeout_seconds

        # Design Decision #11: event-driven polling via file watcher.
        from .watcher import BusEventWaiter
        waiter = BusEventWaiter(self.bus.db_path)
        await waiter.start()
        try:
            while True:
                for task in self._ready_tasks():
                    self._dispatch(task)

                states = [s["status"] for s in self.status.values()]
                if all(s in ("done", "failed", "skipped") for s in states):
                    break
                if time.monotonic() > deadline:
                    for st in self.status.values():
                        if st["status"] in ("pending", "running"):
                            st["status"] = "failed"
                            st["result"] = "mission timeout"
                    break

                for msg in self.bus.receive(limit=20):
                    self._on_message(msg)
                # Design Decision #11: wake on DB change or timeout
                await waiter.wait(timeout=poll_interval)
        finally:
            await waiter.stop()

        ok = all(s["status"] in ("done", "skipped")
                 for s in self.status.values())
        self.bus.set_mission_status(
            self.mission_id, "done" if ok else "failed")
        report = self._write_report(ok)
        log.info("mission %s finished: %s", self.mission_id,
                 "DONE" if ok else "FAILED")
        return report

    def _on_message(self, msg: dict) -> None:
        try:
            payload = json.loads(msg["payload"])
        except json.JSONDecodeError:
            self.bus.ack(msg["msg_id"])
            return
        self.bus.ack(msg["msg_id"])
        if msg["msg_type"] != "result":
            return
        task_id = payload.get("task_id")
        if task_id not in self.status:
            return
        st = self.status[task_id]
        if payload.get("status") == "done":
            st["status"] = "done"
            st["result"] = payload.get("result", "")
        else:
            if st["retries"] < self.spec.max_retries:
                st["retries"] += 1
                st["status"] = "pending"
                log.warning("task %s failed, retry %d/%d", task_id,
                            st["retries"], self.spec.max_retries)
            else:
                st["status"] = "failed"
                st["result"] = payload.get("result", "unknown error")

    def _write_report(self, ok: bool) -> dict:
        report = {
            "mission_id": self.mission_id,
            "name": self.spec.name,
            "objective": self.spec.objective,
            "success": ok,
            "finished_at": datetime.now().isoformat(),
            "tasks": self.status,
        }
        out_dir = MISSIONS_DIR / self.mission_id
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "report.json").write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8")
        report["report_path"] = str(out_dir / "report.json")
        return report


async def run_mission_file(
    path: str, python_agents: list[str],
    qwen_agents: list[str] | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """Run one mission YAML end-to-end.

    *db_path* optionally points the controller bus at an alternate DB
    (used by tests so they never touch the production mesh bus).
    """
    spec = load_mission(path)
    bus = (MessageBus(CONTROLLER_ID) if db_path is None
           else MessageBus(CONTROLLER_ID, db_path=db_path))
    ctrl = MissionController(
        spec, bus,
        python_agents=python_agents, qwen_agents=qwen_agents)
    return await ctrl.run()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a Qwen Mesh v2 YAML mission")
    parser.add_argument("mission_yaml")
    parser.add_argument("--python-agents", default="PW1",
                        help="Comma list of python workers (default PW1)")
    parser.add_argument("--qwen-agents", default="",
                        help="Comma list of qwen agents (optional)")
    args = parser.parse_args()
    py_agents = [a for a in args.python_agents.split(",") if a]
    qw_agents = [a for a in args.qwen_agents.split(",") if a]
    report = asyncio.run(
        run_mission_file(args.mission_yaml, py_agents, qw_agents))
    print(json.dumps({k: report[k] for k in
                      ("mission_id", "success", "report_path")}, indent=2))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
