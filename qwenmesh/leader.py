"""Leader-side coordination: task assignment + result aggregation.

Complements MissionController (YAML-driven) with general-purpose
deterministic coordination. MeshLeader is usable standalone for ad-hoc
assignment, or wired into MissionController.

Design Decision #6: Generalist workers — route by load, not capability.
Decision #8: Check file locks before dispatching; release on completion.
Decision #9: Parse structured results from workers.
Decision #12: Inject knowledge summary into task context; post findings.

Usage:
    from qwenmesh.leader import MeshLeader
    leader = MeshLeader("CTRL")
    
    # Assign a single task
    result = leader.assign_task(
        prompt="Add JWT validation to auth.js",
        files=["src/auth.js"],
        mission_id="m_20260804_120000"
    )
    # {"status": "assigned", "task_id": "...", "assigned_to": "G", "load": 0}
    
    # Collect results (blocks until timeout or all done)
    results = leader.collect_results(timeout=30)
    
    # Aggregate mission summary
    summary = leader.aggregate_mission("m_20260804_120000")
"""
from __future__ import annotations

import json
import time
import uuid

from .logger import get_logger
from .mesh_bus import MessageBus, parse_structured_result

log = get_logger("leader")


class MeshLeader:
    """Deterministic leader coordination: assignment + aggregation.
    
    Does NOT require an LLM — all logic is Python-side. Can be used by
    the Phase 6 leader (Agent C) via MCP tools, or by MissionController
    for YAML-driven missions, or standalone for ad-hoc tasks.
    """

    def __init__(self, agent_id: str = "CTRL",
                 bus: MessageBus | None = None) -> None:
        self.agent_id = agent_id.upper()
        self.bus = bus or MessageBus(self.agent_id)

    # --------------------------------------------------- worker discovery

    def list_eligible_workers(self, role: str = "worker") -> list[dict]:
        """Return online agents with the given role."""
        agents = self.bus.list_agents()
        return [a for a in agents
                if a.get("role") == role and a.get("status") == "online"]

    def worker_load(self, worker_id: str) -> int:
        """Load score: pending+delivered inbox + busy flag."""
        return self.bus.worker_load(worker_id)

    def _pick_worker(self, candidates: list[dict],
                     local_load: dict[str, int] | None = None,
                     strategy: str = "least_busy") -> str | None:
        """Pick a worker using the specified strategy.
        
        Strategies:
            - least_busy: Pick worker with lowest load (default, ties broken alphabetically)
            - round_robin: Cycle through workers in order
            - random: Pick a random worker
        
        local_load: in-memory load added during batch assignment so we
        don't dump everything on the same worker.
        """
        if not candidates:
            return None
        
        if strategy == "round_robin":
            # Use round-robin based on agent name order
            names = sorted([w["name"] for w in candidates])
            if not hasattr(self, '_rr_index'):
                self._rr_index = 0
            name = names[self._rr_index % len(names)]
            self._rr_index += 1
            return name
        
        elif strategy == "random":
            import random
            return random.choice([w["name"] for w in candidates])
        
        else:  # least_busy (default)
            local_load = local_load or {}
            scored = []
            for w in candidates:
                name = w["name"]
                load = self.worker_load(name) + local_load.get(name, 0)
                scored.append((load, name))
            # Sort by load (asc), then name (asc) for determinism
            scored.sort(key=lambda x: (x[0], x[1]))
            return scored[0][1]
    
    def pick_worker(self, strategy: str = "least_busy",
                    kind: str | None = None) -> str | None:
        """Public API: Pick a worker using the specified strategy.
        
        Args:
            strategy: "least_busy", "round_robin", or "random"
            kind: Optional filter by agent kind ("python" or "qwen")
        
        Returns:
            Agent name or None if no eligible workers
        """
        workers = self.list_eligible_workers()
        if kind:
            workers = [w for w in workers if w.get("kind") == kind]
        return self._pick_worker(workers, strategy=strategy)

    # --------------------------------------------------- task assignment

    def assign_task(self, prompt: str, files: list[str] | None = None,
                    mission_id: str = "", priority: int = 0,
                    context: dict | None = None,
                    task_id: str | None = None) -> dict:
        """Assign a task to the least-busy online worker.
        
        Returns:
            {"status": "assigned", "task_id": ..., "assigned_to": ..., "load": ...}
            {"status": "queued", "task_id": ..., "reason": "file locked: ..."}
            {"status": "no_workers", "reason": "no online workers available"}
        
        Synergies:
        - Decision #8: checks file locks before dispatching; queues if busy
        - Decision #12: injects knowledge_summary into context if not provided
        """
        # Generate task_id if not provided
        task_id = task_id or uuid.uuid4().hex[:12]
        files = files or []
        
        # Decision #8: check file locks before dispatching
        if files:
            locked_by_others = []
            for f in files:
                lock = self.bus.check_lock(f)
                if lock and lock.get("holder") != self.agent_id:
                    locked_by_others.append((f, lock.get("holder")))
            if locked_by_others:
                # Queue the task — locks may free later
                reason = ", ".join(f"{p} (held by {h})" for p, h in locked_by_others)
                self.bus.record_task(
                    task_id=task_id, prompt=prompt, assigned_to="",
                    mission_id=mission_id, files=files,
                    context=json.dumps(context or {}),
                    priority=priority, status="queued"
                )
                log.info("task %s queued (files locked): %s", task_id, reason)
                return {"status": "queued", "task_id": task_id, "reason": reason}
        
        # Pick least-busy worker
        workers = self.list_eligible_workers()
        if not workers:
            log.warning("no online workers for task %s", task_id)
            return {"status": "no_workers", "task_id": task_id,
                    "reason": "no online workers available"}
        
        worker = self._pick_worker(workers)
        if not worker:
            return {"status": "no_workers", "task_id": task_id,
                    "reason": "no eligible workers"}
        
        # Decision #12: inject knowledge summary if not in context
        if context is None:
            context = {}
        if "knowledge" not in context:
            kb_summary = self.bus.knowledge_summary(max_entries=10, max_chars=1000)
            if kb_summary:
                context["knowledge"] = kb_summary
        
        # Record task in DB
        self.bus.record_task(
            task_id=task_id, prompt=prompt, assigned_to=worker,
            mission_id=mission_id, files=files,
            context=json.dumps(context), priority=priority,
            status="assigned"
        )
        
        # Build task envelope and send
        payload = {
            "task_id": task_id,
            "prompt": prompt,
            "files": files,
            "report_to": self.agent_id,
            "mission_id": mission_id,
            "context": context,
        }
        self.bus.send(worker, json.dumps(payload), msg_type="task",
                      priority=priority, mission_id=mission_id or None)
        
        load = self.worker_load(worker)
        log.info("task %s assigned to %s (load=%d)", task_id, worker, load)
        return {"status": "assigned", "task_id": task_id,
                "assigned_to": worker, "load": load}

    def assign_tasks(self, specs: list[dict], mission_id: str = "") -> list[dict]:
        """Batch assignment with local load accounting.
        
        Each spec is a dict with keys: prompt, files, priority, context, task_id.
        Returns list of assignment results (one per spec).
        """
        local_load: dict[str, int] = {}
        results = []
        for spec in specs:
            res = self.assign_task(
                prompt=spec.get("prompt", ""),
                files=spec.get("files"),
                mission_id=mission_id,
                priority=spec.get("priority", 0),
                context=spec.get("context"),
                task_id=spec.get("task_id"),
            )
            # Track local load for subsequent assignments in this batch
            if res.get("status") == "assigned":
                worker = res["assigned_to"]
                local_load[worker] = local_load.get(worker, 0) + 1
            results.append(res)
        return results

    def dispatch_queued(self, mission_id: str = "") -> list[dict]:
        """Retry tasks that were queued due to file lock conflicts.
        
        Returns list of assignment results for tasks that were successfully
        dispatched (status changed from "queued" to "assigned").
        """
        queued = self.bus.list_tasks(mission_id=mission_id, status="queued")
        results = []
        for t in queued:
            # Re-check locks
            files = t.get("files_parsed") or []
            can_dispatch = True
            for f in files:
                lock = self.bus.check_lock(f)
                if lock and lock.get("holder") != self.agent_id:
                    can_dispatch = False
                    break
            if not can_dispatch:
                continue
            
            # Pick least-busy worker
            workers = self.list_eligible_workers()
            if not workers:
                continue
            worker = self._pick_worker(workers)
            if not worker:
                continue
            
            # Update existing task record (not insert new)
            context = json.loads(t["context"]) if t.get("context") else {}
            self.bus.update_task(
                t["task_id"],
                assigned_to=worker,
                status="assigned",
                context=json.dumps(context),
            )
            
            # Build task envelope and send
            payload = {
                "task_id": t["task_id"],
                "prompt": t["prompt"],
                "files": files,
                "report_to": self.agent_id,
                "mission_id": t.get("mission_id") or "",
                "context": context,
            }
            self.bus.send(worker, json.dumps(payload), msg_type="task",
                          priority=t.get("priority", 0),
                          mission_id=t.get("mission_id") or None)
            
            load = self.worker_load(worker)
            log.info("task %s dispatched (was queued) to %s",
                     t["task_id"], worker)
            results.append({
                "status": "assigned",
                "task_id": t["task_id"],
                "assigned_to": worker,
                "load": load,
            })
        return results

    # --------------------------------------------------- retry logic (feedback loop)

    def retry_task(self, task_id: str, hint: str = "",
                   max_attempts: int = 3, strategy: str = "least_busy") -> dict:
        """Retry a failed/partial task with an optional feedback hint.
        
        This implements the feedback loop: when a task fails or produces
        partial results, the leader can add hints about what went wrong
        and re-dispatch to a (possibly different) worker.
        
        The hint is appended to the original prompt so the worker knows
        what to fix. The attempt number is tracked in the task context.
        
        Args:
            task_id: ID of the task to retry
            hint: Feedback/hint about what went wrong (e.g., "API returned 401")
            max_attempts: Maximum retry attempts before giving up
            strategy: Worker selection strategy
        
        Returns:
            {status: "retried", task_id, assigned_to, attempt, hint}
            {status: "no_task", reason: "task not found"}
            {status: "max_retries", reason: "..."}
            {status: "no_workers", reason: "..."}
        """
        task = self.bus.get_task(task_id)
        if not task:
            return {"status": "no_task", "reason": "task not found"}
        
        # Check attempt count
        context = {}
        if task.get("context"):
            try:
                context = json.loads(task["context"])
            except (json.JSONDecodeError, TypeError):
                pass
        
        attempt = context.get("_retry_attempt", 0) + 1
        if attempt > max_attempts:
            return {
                "status": "max_retries",
                "task_id": task_id,
                "attempts": attempt - 1,
                "reason": f"exceeded {max_attempts} attempts"
            }
        
        # Build enhanced prompt with feedback
        original_prompt = task.get("prompt", "")
        if hint:
            feedback_block = (
                f"\n\n--- FEEDBACK FROM PREVIOUS ATTEMPT (#{attempt-1}) ---\n"
                f"The previous attempt failed or was incomplete.\n"
                f"HINT: {hint}\n"
                f"Please address this and try again.\n"
                f"--- END FEEDBACK ---\n"
            )
            new_prompt = original_prompt + feedback_block
        else:
            new_prompt = original_prompt
        
        # Update context with attempt number
        context["_retry_attempt"] = attempt
        context["_last_retry_hint"] = hint
        
        # Pick a worker (possibly different from original)
        workers = self.list_eligible_workers()
        if not workers:
            return {"status": "no_workers", "task_id": task_id,
                    "reason": "no online workers"}
        
        worker = self._pick_worker(workers, strategy=strategy)
        if not worker:
            return {"status": "no_workers", "task_id": task_id,
                    "reason": "no eligible workers"}
        
        # Update task record
        files = task.get("files_parsed") or []
        self.bus.update_task(
            task_id,
            prompt=new_prompt,
            assigned_to=worker,
            status="assigned",
            context=json.dumps(context),
        )
        
        # Build task envelope and send
        payload = {
            "task_id": task_id,
            "prompt": new_prompt,
            "files": files,
            "report_to": self.agent_id,
            "mission_id": task.get("mission_id") or "",
            "context": context,
        }
        self.bus.send(worker, json.dumps(payload), msg_type="task",
                      priority=task.get("priority", 0),
                      mission_id=task.get("mission_id") or None)
        
        log.info("task %s retried (attempt %d) -> %s (hint: %s)",
                 task_id, attempt, worker, hint or "none")
        return {
            "status": "retried",
            "task_id": task_id,
            "assigned_to": worker,
            "attempt": attempt,
            "hint": hint,
        }

    # --------------------------------------------------- batch dispatch

    def dispatch_batch(self, tasks: list[dict], mission_id: str = "",
                       strategy: str = "least_busy") -> dict:
        """Dispatch multiple tasks at once with smart routing.
        
        Enhanced version of assign_tasks that:
        1. Uses the specified routing strategy
        2. Tracks total load changes across the batch
        3. Returns a summary with dispatched/skipped counts
        
        Args:
            tasks: List of task dicts with keys: prompt, files, priority, context, task_id
            mission_id: Mission ID for all tasks
            strategy: "least_busy", "round_robin", or "random"
        
        Returns:
            {
                "dispatched": [...],  # successfully assigned
                "queued": [...],      # queued due to locks
                "skipped": [...],     # no workers
                "total_dispatched": N,
                "total_queued": N,
                "total_skipped": N,
                "total_load_before": N,
                "total_load_after": N,
            }
        """
        # Calculate initial total load
        workers = self.list_eligible_workers()
        total_load_before = sum(self.worker_load(w["name"]) for w in workers)
        
        local_load: dict[str, int] = {}
        dispatched = []
        queued = []
        skipped = []
        
        for task_spec in tasks:
            prompt = task_spec.get("prompt", "")
            files = task_spec.get("files") or []
            priority = task_spec.get("priority", 0)
            context = task_spec.get("context")
            task_id = task_spec.get("task_id")
            
            # Check file locks
            if files:
                locked = False
                for f in files:
                    lock = self.bus.check_lock(f)
                    if lock and lock.get("holder") != self.agent_id:
                        locked = True
                        break
                if locked:
                    # Generate task_id if needed
                    task_id = task_id or uuid.uuid4().hex[:12]
                    self.bus.record_task(
                        task_id=task_id, prompt=prompt, assigned_to="",
                        mission_id=mission_id, files=files,
                        context=json.dumps(context or {}),
                        priority=priority, status="queued"
                    )
                    queued.append({"task_id": task_id, "reason": "file locked"})
                    continue
            
            # Pick worker using strategy
            worker = self._pick_worker(workers, local_load=local_load,
                                       strategy=strategy)
            if not worker:
                task_id = task_id or uuid.uuid4().hex[:12]
                skipped.append({"task_id": task_id, "reason": "no workers"})
                continue
            
            # Generate task_id if needed
            task_id = task_id or uuid.uuid4().hex[:12]
            
            # Inject knowledge if not present
            if context is None:
                context = {}
            if "knowledge" not in context:
                kb_summary = self.bus.knowledge_summary(max_entries=10, max_chars=1000)
                if kb_summary:
                    context["knowledge"] = kb_summary
            
            # Record and send
            self.bus.record_task(
                task_id=task_id, prompt=prompt, assigned_to=worker,
                mission_id=mission_id, files=files,
                context=json.dumps(context), priority=priority,
                status="assigned"
            )
            payload = {
                "task_id": task_id,
                "prompt": prompt,
                "files": files,
                "report_to": self.agent_id,
                "mission_id": mission_id,
                "context": context,
            }
            self.bus.send(worker, json.dumps(payload), msg_type="task",
                          priority=priority, mission_id=mission_id or None)
            
            # Track local load
            local_load[worker] = local_load.get(worker, 0) + 1
            load = self.worker_load(worker)
            dispatched.append({
                "task_id": task_id,
                "assigned_to": worker,
                "load": load,
            })
        
        # Calculate final load
        total_load_after = sum(self.worker_load(w["name"]) for w in workers)
        
        log.info("batch dispatch: %d dispatched, %d queued, %d skipped",
                 len(dispatched), len(queued), len(skipped))
        return {
            "dispatched": dispatched,
            "queued": queued,
            "skipped": skipped,
            "total_dispatched": len(dispatched),
            "total_queued": len(queued),
            "total_skipped": len(skipped),
            "total_load_before": total_load_before,
            "total_load_after": total_load_after,
            "strategy": strategy,
        }

    # --------------------------------------------------- result collection

    def collect_results(self, timeout: float | None = None,
                        mission_id: str = "") -> list[dict]:
        """Collect and process incoming result messages.
        
        For each result:
        1. Parse payload JSON → inner "result" field → parse_structured_result
        2. Update task record (status, result)
        3. Release locks on files_changed (Decision #8 synergy)
        4. Post key_findings to blackboard (Decision #12 synergy)
        5. Ack the message
        
        If timeout is None, returns immediately with whatever is in inbox.
        If timeout > 0, polls until timeout or all tasks done.
        
        Returns list of normalized result dicts.
        """
        results = []
        deadline = time.monotonic() + timeout if timeout else None
        
        while True:
            msgs = self.bus.receive(limit=20)
            for msg in msgs:
                if msg.get("msg_type") != "result":
                    self.bus.ack(msg["msg_id"])
                    continue
                
                res = self._process_result(msg, mission_id)
                if res:
                    results.append(res)
            
            # Check if we should stop
            if timeout is None:
                break
            if time.monotonic() >= deadline:
                break
            # Check if all tasks for this mission are done
            if mission_id:
                tasks = self.bus.list_tasks(mission_id=mission_id)
                if tasks and all(t["status"] in ("done", "partial", "failed")
                                 for t in tasks):
                    break
            time.sleep(0.5)
        
        return results

    def _process_result(self, msg: dict, mission_id: str = "") -> dict | None:
        """Process one result message: parse, update task, release locks, post knowledge."""
        try:
            payload = json.loads(msg["payload"])
        except (json.JSONDecodeError, TypeError):
            log.warning("bad result payload %s; acking", msg.get("msg_id"))
            self.bus.ack(msg["msg_id"])
            return None
        
        task_id = payload.get("task_id")
        agent = payload.get("agent", msg.get("from_agent", "?"))
        
        # Check if worker used structured output protocol
        is_structured = payload.get("structured", False)
        
        # Parse the inner "result" field (Decision #9)
        raw_result = payload.get("result")
        parsed = parse_structured_result(raw_result)
        
        # Preserve the 'answer' field from structured output if present
        if isinstance(raw_result, dict) and "answer" in raw_result:
            parsed["answer"] = raw_result["answer"]
        
        # Get mission_id from payload or message (fallback to parameter)
        msg_mission = payload.get("mission_id") or msg.get("mission_id") or mission_id
        
        # Update task record
        if task_id:
            self.bus.update_task(
                task_id,
                status=parsed.get("status", "done"),
                result=parsed,
            )
        
        # Decision #8: release locks on files_changed
        files_changed = parsed.get("files_changed") or []
        for f in files_changed:
            self.bus.break_lock(f)  # Leader force-releases
            log.debug("lock released on %s (files_changed)", f)
        
        # Decision #12: post key_findings to blackboard
        findings = parsed.get("key_findings")
        if findings and task_id:
            key = f"{task_id}:findings"
            tags = "auto,findings"
            if msg_mission:
                tags += f",{msg_mission}"
            self.bus.post_knowledge(key, findings, tags=tags)
        
        # Ack the message
        self.bus.ack(msg["msg_id"])
        
        log.info("result collected: task=%s agent=%s status=%s structured=%s",
                 task_id, agent, parsed.get("status"), is_structured)
        return {
            "task_id": task_id,
            "agent": agent,
            "status": parsed.get("status"),
            "parsed": parsed,
            "msg_id": msg.get("msg_id"),
            "structured": is_structured,
        }

    # --------------------------------------------------- mission aggregation

    def aggregate_mission(self, mission_id: str) -> dict:
        """Aggregate all task results for a mission into a summary.
        
        Returns:
            {
                "mission_id": ...,
                "total": N,
                "done": N, "partial": N, "failed": N, "queued": N, "running": N,
                "status": "complete" | "partial" | "failed" | "running",
                "files_changed": [...],
                "key_findings": [...],
                "next_steps": [...],
                "tasks": [...]
            }
        
        Also calls bus.set_mission_status(mission_id, status).
        """
        tasks = self.bus.list_tasks(mission_id=mission_id)
        if not tasks:
            return {"mission_id": mission_id, "total": 0, "status": "empty",
                    "tasks": []}
        
        # Count by status
        counts = {"done": 0, "partial": 0, "failed": 0,
                  "queued": 0, "assigned": 0, "superseded": 0}
        for t in tasks:
            st = t.get("status", "assigned")
            counts[st] = counts.get(st, 0) + 1
        
        # Aggregate results
        files_changed = []
        key_findings = []
        next_steps = []
        for t in tasks:
            result = t.get("result_parsed")
            if result:
                files_changed.extend(result.get("files_changed") or [])
                kf = result.get("key_findings")
                if kf:
                    key_findings.append(kf)
                ns = result.get("next_steps")
                if ns:
                    next_steps.append(ns)
        
        # Determine mission status
        terminal = counts["done"] + counts["partial"] + counts["failed"]
        total = len(tasks)
        if terminal < total:
            status = "running"
        elif counts["failed"] > 0 and counts["done"] == 0:
            status = "failed"
        elif counts["failed"] > 0 or counts["partial"] > 0:
            status = "partial"
        else:
            status = "complete"
        
        # Update mission status in DB
        self.bus.set_mission_status(mission_id, status)
        
        # Deduplicate files_changed
        files_changed = list(dict.fromkeys(files_changed))
        
        summary = {
            "mission_id": mission_id,
            "total": total,
            "done": counts["done"],
            "partial": counts["partial"],
            "failed": counts["failed"],
            "queued": counts["queued"],
            "assigned": counts["assigned"],
            "status": status,
            "files_changed": files_changed,
            "key_findings": key_findings,
            "next_steps": next_steps,
            "tasks": tasks,
        }
        log.info("mission %s aggregated: %s (%d/%d done)",
                 mission_id, status, counts["done"], total)
        return summary


if __name__ == "__main__":
    # Quick self-test
    import sys
    leader = MeshLeader("CTRL")
    if len(sys.argv) > 1 and sys.argv[1] == "aggregate":
        mission_id = sys.argv[2] if len(sys.argv) > 2 else ""
        summary = leader.aggregate_mission(mission_id)
        print(json.dumps(summary, indent=2, default=str))
    else:
        workers = leader.list_eligible_workers()
        print(f"Eligible workers: {[w['name'] for w in workers]}")
        for w in workers:
            print(f"  {w['name']}: load={leader.worker_load(w['name'])}")
