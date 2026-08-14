"""SQLite-backed message bus for Qwen Mesh v2.

Replaces the fragile file-based inbox of the original AgentBus with an
atomic, queryable, persistent message store. Exposed two ways:

1. In-process Python API (``MessageBus``) - used by the mission
   controller, monitor and Python agents.
2. MCP server over stdio (``python -m qwenmesh.mesh_bus --agent-id A``)
   - lets ANY MCP client (including patched Qwen agents) send/receive
   mesh messages through the standard tool-call interface.

Run as MCP stdio server:
    python -m qwenmesh.mesh_bus --agent-id A
Quick in-process self test:
    python -m qwenmesh.mesh_bus --agent-id A --selftest
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import DB_PATH
from .logger import get_logger

log = get_logger("mesh_bus")

VALID_MSG_TYPES = {"task", "result", "report", "control", "chat"}


SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id TEXT UNIQUE NOT NULL,
    from_agent TEXT NOT NULL,
    to_agent TEXT NOT NULL,
    msg_type TEXT NOT NULL DEFAULT 'task',
    priority INTEGER NOT NULL DEFAULT 0,
    mission_id TEXT,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    acked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_inbox
    ON messages (to_agent, status, priority DESC, id);
CREATE INDEX IF NOT EXISTS idx_messages_mission
    ON messages (mission_id);
CREATE TABLE IF NOT EXISTS agents (
    name TEXT PRIMARY KEY,
    role TEXT NOT NULL DEFAULT 'worker',
    kind TEXT NOT NULL DEFAULT 'python',
    status TEXT NOT NULL DEFAULT 'offline',
    last_seen TEXT,
    current_task TEXT,
    progress TEXT
);
CREATE TABLE IF NOT EXISTS missions (
    mission_id TEXT PRIMARY KEY,
    goal TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS locks (
    path TEXT PRIMARY KEY,
    holder TEXT NOT NULL,
    task_id TEXT,
    acquired_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_locks_expires ON locks (expires_at);
CREATE TABLE IF NOT EXISTS knowledge (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    source TEXT NOT NULL,
    tags TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_source ON knowledge (source);
CREATE INDEX IF NOT EXISTS idx_knowledge_updated ON knowledge (updated_at);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    mission_id TEXT,
    assigned_to TEXT,
    prompt TEXT NOT NULL,
    files TEXT,
    context TEXT,
    status TEXT NOT NULL DEFAULT 'assigned',
    result TEXT,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_mission ON tasks (mission_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);
CREATE INDEX IF NOT EXISTS idx_tasks_assigned ON tasks (assigned_to);
CREATE TABLE IF NOT EXISTS dead_letter (
    msg_id TEXT PRIMARY KEY,
    from_agent TEXT NOT NULL,
    to_agent TEXT NOT NULL,
    msg_type TEXT NOT NULL DEFAULT 'task',
    priority INTEGER NOT NULL DEFAULT 0,
    mission_id TEXT,
    payload TEXT NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    reason TEXT,
    created_at TEXT NOT NULL,
    failed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dead_letter_to ON dead_letter (to_agent);
CREATE INDEX IF NOT EXISTS idx_dead_letter_mission ON dead_letter (mission_id);
"""

# Phase 8: Max nacks before a message is moved to the dead letter queue
MAX_NACK_FAILURES = 3


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _norm_path(p: str) -> str:
    """Normalize file path so 'C:/Foo/Bar' and 'c:\\foo\\bar' collide."""
    return os.path.normcase(os.path.normpath(str(p)))


class MessageBus:
    """SQLite message bus. One instance per agent; the DB is shared."""

    def __init__(self, agent_id: str, db_path: Path | str = DB_PATH) -> None:
        self.agent_id = str(agent_id).upper()
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _ensure_schema(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)
            # Migration: Add progress tracking columns if missing
            try:
                conn.execute("SELECT current_task FROM agents LIMIT 1")
            except sqlite3.OperationalError:
                log.info("migrating agents table: adding progress columns")
                conn.execute("ALTER TABLE agents ADD COLUMN current_task TEXT")
                conn.execute("ALTER TABLE agents ADD COLUMN progress TEXT")
            # Phase 8: Add failures column to messages for dead-letter tracking
            try:
                conn.execute("SELECT failures FROM messages LIMIT 1")
            except sqlite3.OperationalError:
                log.info("migrating messages table: adding failures column")
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN failures INTEGER "
                    "NOT NULL DEFAULT 0"
                )

    # ---------------------------------------------------------- send
    def send(
        self,
        to_agent: str,
        payload: str,
        msg_type: str = "task",
        priority: int = 0,
        mission_id: str | None = None,
        from_agent: str | None = None,
    ) -> str:
        """Insert a message and return its msg_id."""
        if msg_type not in VALID_MSG_TYPES:
            raise ValueError(f"msg_type must be one of {sorted(VALID_MSG_TYPES)}")
        msg_id = uuid.uuid4().hex[:12]
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO messages "
                "(msg_id, from_agent, to_agent, msg_type, priority, "
                " mission_id, payload, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    msg_id,
                    (from_agent or self.agent_id).upper(),
                    str(to_agent).upper(),
                    msg_type,
                    int(priority),
                    mission_id,
                    payload,
                    "pending",
                    _utcnow(),
                ),
            )
        log.info("send %s -> %s [%s] %s", self.agent_id, to_agent, msg_type, msg_id)
        return msg_id

    # ------------------------------------------------------- receive
    def receive(self, limit: int = 10) -> list[dict]:
        """Fetch my pending messages (highest priority first, FIFO).

        Marks them 'delivered'. Call ``ack(msg_id)`` after processing;
        the monitor re-queues messages stuck in 'delivered' too long.
        """
        now = _utcnow()
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE to_agent=? AND status='pending' "
                "ORDER BY priority DESC, id ASC LIMIT ?",
                (self.agent_id, int(limit)),
            ).fetchall()
            out = [dict(r) for r in rows]
            if out:
                conn.execute(
                    "UPDATE messages SET status='delivered', delivered_at=? "
                    "WHERE msg_id IN (%s)" % ",".join("?" * len(out)),
                    [now] + [m["msg_id"] for m in out],
                )
        return out

    def ack(self, msg_id: str) -> bool:
        """Mark a delivered message as processed. Returns True if found."""
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE messages SET status='acked', acked_at=? WHERE msg_id=?",
                (_utcnow(), msg_id),
            )
            return cur.rowcount > 0

    def nack(self, msg_id: str, reason: str = "") -> bool:
        """Re-queue a delivered message (consumer failed to process it).

        Phase 8: Tracks failure count. After MAX_NACK_FAILURES, the message
        is moved to the dead_letter queue instead of being re-queued.
        Returns True if the message was found and processed.
        """
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT *, failures FROM messages "
                "WHERE msg_id=? AND status='delivered'",
                (msg_id,),
            ).fetchone()
            if not row:
                return False

            new_failures = (row["failures"] or 0) + 1

            if new_failures >= MAX_NACK_FAILURES:
                # Move to dead-letter queue
                conn.execute(
                    "INSERT OR REPLACE INTO dead_letter "
                    "(msg_id, from_agent, to_agent, msg_type, priority, "
                    " mission_id, payload, failures, reason, created_at, "
                    " failed_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (row["msg_id"], row["from_agent"], row["to_agent"],
                     row["msg_type"], row["priority"], row["mission_id"],
                     row["payload"], new_failures, reason,
                     row["created_at"], _utcnow()),
                )
                conn.execute(
                    "DELETE FROM messages WHERE msg_id=?", (msg_id,))
                log.warning(
                    "message %s moved to dead-letter queue after %d "
                    "failures: %s", msg_id, new_failures, reason)
            else:
                # Re-queue with incremented failure count
                conn.execute(
                    "UPDATE messages SET status='pending', "
                    "delivered_at=NULL, failures=? WHERE msg_id=?",
                    (new_failures, msg_id),
                )
                log.info("message %s re-queued (failures=%d)",
                         msg_id, new_failures)
            return True

    def register(self, role: str | None = None,
                 kind: str | None = None) -> None:
        """Register (or refresh) this agent on the bus.

        Safe upsert: an explicit *role*/*kind* always wins, but omitted
        values (None) never clobber what is already stored.  A bare
        ``register()`` -- e.g. from the stdio MCP server that Qwen
        Desktop spawns on startup -- therefore only refreshes
        status/last_seen and cannot overwrite the kind/role set by
        QwenWorker.start() or the mission controller.
        """
        with closing(self._connect()) as conn, conn:
            if role is None or kind is None:
                row = conn.execute(
                    "SELECT role, kind FROM agents WHERE name=?",
                    (self.agent_id,),
                ).fetchone()
            else:
                row = None
            final_role = (role if role is not None
                          else (row["role"] if row else "worker"))
            final_kind = (kind if kind is not None
                          else (row["kind"] if row else "python"))
            conn.execute(
                "INSERT INTO agents (name, role, kind, status, last_seen, "
                "current_task, progress) "
                "VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET role=excluded.role, "
                "kind=excluded.kind, status='online', last_seen=excluded.last_seen",
                (self.agent_id, final_role, final_kind, "online",
                 _utcnow(), None, None),
            )

    def heartbeat(self, current_task: str | None = None, 
                  progress: str | None = None) -> None:
        """Update agent liveness and optional progress info.
        
        Args:
            current_task: ID or description of task being worked on
            progress: Human-readable progress (e.g., "65%", "Editing auth.js line 120")
        """
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE agents SET status='online', last_seen=?, "
                "current_task=?, progress=? WHERE name=?",
                (_utcnow(), current_task, progress, self.agent_id),
            )

    def send_progress(self, task_id: str, progress_pct: str, 
                      current_action: str) -> None:
        """Send a detailed progress update for the current task.
        
        This is the structured progress format from Design Decision #10.
        """
        progress_json = json.dumps({
            "task_id": task_id,
            "progress": progress_pct,
            "current_action": current_action,
            "timestamp": _utcnow()
        })
        self.heartbeat(current_task=task_id, progress=progress_json)

    # ------------------------------------------------------- queries
    def list_agents(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM agents ORDER BY name"
            ).fetchall()
        agents = [dict(r) for r in rows]
        # Parse progress JSON for readability
        for agent in agents:
            if agent.get("progress"):
                try:
                    agent["progress_parsed"] = json.loads(agent["progress"])
                except (json.JSONDecodeError, TypeError):
                    agent["progress_parsed"] = None
        return agents

    def get_agent_progress(self, agent_id: str) -> dict | None:
        """Get current progress info for a specific agent."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT name, status, last_seen, current_task, progress "
                "FROM agents WHERE name=?",
                (agent_id.upper(),)
            ).fetchone()
        if not row:
            return None
        agent = dict(row)
        if agent.get("progress"):
            try:
                agent["progress_parsed"] = json.loads(agent["progress"])
            except (json.JSONDecodeError, TypeError):
                agent["progress_parsed"] = None
        return agent

    # ----------------------------------------------------- file locks
    # Design Decision #8: File locking with TTL to prevent merge conflicts.
    # All operations are atomic (SQLite transaction) and crash-safe (TTL).

    def acquire_lock(self, path: str, ttl_seconds: float = 300.0,
                     task_id: str = "") -> bool:
        """Atomically acquire a file lock with TTL. Returns True if acquired."""
        path = _norm_path(path)
        now_dt = datetime.now(timezone.utc)
        now = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        expires = (now_dt + timedelta(seconds=ttl_seconds)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        with closing(self._connect()) as conn, conn:
            # Lazy GC: remove any expired locks first
            conn.execute("DELETE FROM locks WHERE expires_at <= ?", (now,))
            # INSERT OR IGNORE: succeeds (rowcount=1) only if path is free
            cur = conn.execute(
                "INSERT OR IGNORE INTO locks "
                "(path, holder, task_id, acquired_at, expires_at) "
                "VALUES (?,?,?,?,?)",
                (path, self.agent_id, task_id, now, expires),
            )
        acquired = cur.rowcount == 1
        if acquired:
            log.info("lock acquired %s on %s (ttl=%ds)",
                     self.agent_id, path, int(ttl_seconds))
        else:
            log.debug("lock busy %s on %s", self.agent_id, path)
        return acquired

    def release_lock(self, path: str) -> bool:
        """Release a lock I hold. Returns True if released."""
        path = _norm_path(path)
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM locks WHERE path=? AND holder=?",
                (path, self.agent_id),
            )
        if cur.rowcount:
            log.info("lock released %s on %s", self.agent_id, path)
        return cur.rowcount > 0

    def break_lock(self, path: str) -> bool:
        """Force-release any lock (leader circuit-breaker). Returns True if released."""
        path = _norm_path(path)
        with closing(self._connect()) as conn, conn:
            cur = conn.execute("DELETE FROM locks WHERE path=?", (path,))
        if cur.rowcount:
            log.info("lock force-broken on %s by %s", path, self.agent_id)
        return cur.rowcount > 0

    def check_lock(self, path: str) -> dict | None:
        """Return active (non-expired) lock info or None if free."""
        path = _norm_path(path)
        now = _utcnow()
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM locks WHERE path=? AND expires_at > ?",
                (path, now),
            ).fetchone()
        return dict(row) if row else None

    def list_locks(self) -> list[dict]:
        """Return all active (non-expired) locks."""
        now = _utcnow()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM locks WHERE expires_at > ? ORDER BY acquired_at",
                (now,),
            ).fetchall()
        return [dict(r) for r in rows]

    def acquire_locks(self, paths: list[str], ttl_seconds: float = 300.0,
                      task_id: str = "") -> tuple[list[str], list[str]]:
        """Acquire multiple locks atomically (all-or-nothing).

        Returns (acquired_paths, failed_paths). On any failure, all
        successfully-acquired locks in this batch are rolled back via the
        transaction, leaving no partial state.
        """
        paths = [_norm_path(p) for p in paths]
        if not paths:
            return ([], [])
        now_dt = datetime.now(timezone.utc)
        now = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        expires = (now_dt + timedelta(seconds=ttl_seconds)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        try:
            with closing(self._connect()) as conn, conn:
                # GC expired
                conn.execute("DELETE FROM locks WHERE expires_at <= ?", (now,))
                # Plain INSERT: IntegrityError on conflict → transaction rolls back
                for p in paths:
                    conn.execute(
                        "INSERT INTO locks "
                        "(path, holder, task_id, acquired_at, expires_at) "
                        "VALUES (?,?,?,?,?)",
                        (p, self.agent_id, task_id, now, expires),
                    )
            log.info("locks acquired %s on %d files", self.agent_id, len(paths))
            return (paths, [])
        except sqlite3.IntegrityError:
            # One or more paths busy — transaction rolled back, no partial lock
            with closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT path FROM locks WHERE path IN (%s) AND expires_at > ?"
                    % ",".join("?" * len(paths)),
                    paths + [now],
                ).fetchall()
                blocked = [r["path"] for r in rows]
            return ([], blocked if blocked else paths)

    def refresh_locks_owned(self, ttl_seconds: float = 300.0) -> int:
        """Extend expires_at on all locks I hold. Returns count refreshed."""
        now_dt = datetime.now(timezone.utc)
        now = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        expires = (now_dt + timedelta(seconds=ttl_seconds)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE locks SET expires_at=? WHERE holder=? AND expires_at > ?",
                (expires, self.agent_id, now),
            )
        if cur.rowcount:
            log.debug("refreshed %d lock(s) owned by %s",
                      cur.rowcount, self.agent_id)
        return cur.rowcount

    # --------------------------------------------------- knowledge base
    # Design Decision #12: Shared knowledge blackboard so workers can post
    # discoveries for siblings to reuse, reducing redundant file reading.

    def post_knowledge(self, key: str, value: str, tags: str = "") -> bool:
        """Insert or update a knowledge entry. Returns True."""
        key = str(key).strip()
        if not key:
            return False
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO knowledge (key, value, source, tags, updated_at) "
                "VALUES (?,?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                "source=excluded.source, tags=excluded.tags, "
                "updated_at=excluded.updated_at",
                (key, str(value), self.agent_id, str(tags), _utcnow()),
            )
        log.info("knowledge posted by %s: %s", self.agent_id, key)
        return True

    def get_knowledge(self, key: str) -> dict | None:
        """Get one knowledge entry by key, or None."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM knowledge WHERE key=?", (key,)
            ).fetchone()
        return dict(row) if row else None

    def list_knowledge(self, pattern: str = "", tags: str = "",
                       limit: int = 100) -> list[dict]:
        """List knowledge entries, optionally filtered by key pattern
        (SQL LIKE) and/or tag substring. Ordered by updated_at DESC."""
        clauses: list[str] = []
        params: list = []
        if pattern:
            clauses.append("key LIKE ?")
            params.append(pattern)
        if tags:
            clauses.append("tags LIKE ?")
            params.append(f"%{tags}%")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT * FROM knowledge{where} "
                f"ORDER BY updated_at DESC LIMIT ?",
                (*params, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_knowledge(self, key: str, force: bool = False) -> bool:
        """Delete a knowledge entry. By default only the original source
        (self.agent_id) can delete it. Use force=True for leader override."""
        with closing(self._connect()) as conn, conn:
            if force:
                cur = conn.execute(
                    "DELETE FROM knowledge WHERE key=?", (key,))
            else:
                cur = conn.execute(
                    "DELETE FROM knowledge WHERE key=? AND source=?",
                    (key, self.agent_id),
                )
        if cur.rowcount:
            log.info("knowledge deleted by %s: %s", self.agent_id, key)
        return cur.rowcount > 0

    def knowledge_summary(self, max_entries: int = 20,
                          max_chars: int = 2000) -> str:
        """Format a compact summary of knowledge entries suitable for
        injecting into a task prompt context. Empty string if no entries."""
        entries = self.list_knowledge(limit=max_entries)
        if not entries:
            return ""
        lines = ["=== SHARED KNOWLEDGE ==="]
        for e in entries:
            tags_str = f" [tags: {e['tags']}]" if e.get("tags") else ""
            line = (f"- {e['key']}: {e['value']} "
                    f"[source: {e['source']}]{tags_str}")
            lines.append(line)
        result = "\n".join(lines)
        if len(result) > max_chars:
            result = result[:max_chars - 20] + "\n... (truncated)"
        return result

    def create_mission(self, mission_id: str, goal: str) -> None:
        now = _utcnow()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO missions (mission_id, goal, status, created_at, updated_at) "
                "VALUES (?,?,?,?,?) "
                "ON CONFLICT(mission_id) DO UPDATE SET goal=excluded.goal, "
                "updated_at=excluded.updated_at",
                (mission_id, goal, "running", now, now),
            )

    def set_mission_status(self, mission_id: str, status: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE missions SET status=?, updated_at=? WHERE mission_id=?",
                (status, _utcnow(), mission_id),
            )

    def mission_status(self, mission_id: str) -> dict:
        """Full picture of one mission: meta + message traffic + tasks."""
        with closing(self._connect()) as conn:
            meta = conn.execute(
                "SELECT * FROM missions WHERE mission_id=?", (mission_id,)
            ).fetchone()
            msgs = conn.execute(
                "SELECT msg_id, from_agent, to_agent, msg_type, status, "
                "created_at, payload FROM messages WHERE mission_id=? "
                "ORDER BY id",
                (mission_id,),
            ).fetchall()
        return {
            "mission": dict(meta) if meta else None,
            "messages": [dict(m) for m in msgs],
            "counts": _count_by(msgs, "status"),
        }

    # ----------------------------------------------------- task tracking
    # Phase 6: Persistent task tracking for leader assignment/aggregation.
    # Records every task dispatched by the leader; updated when results arrive.

    def record_task(self, task_id: str, prompt: str,
                    assigned_to: str = "", mission_id: str = "",
                    files: list[str] | None = None,
                    context: str = "", priority: int = 0,
                    status: str = "assigned") -> str:
        """Insert a new task record. Returns the task_id."""
        now = _utcnow()
        files_json = json.dumps(files or [])
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO tasks "
                "(task_id, mission_id, assigned_to, prompt, files, context, "
                " status, priority, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (task_id, mission_id or None,
                 (assigned_to or "").upper() or None,
                 prompt, files_json, context, status,
                 int(priority), now, now),
            )
        log.info("task recorded %s -> %s [%s]",
                 task_id, assigned_to or "?", status)
        return task_id

    def update_task(self, task_id: str, **fields) -> bool:
        """Update one or more fields on a task record. Returns True if found."""
        if not fields:
            return False
        fields.setdefault("updated_at", _utcnow())
        # Serialize files list to JSON
        if "files" in fields and isinstance(fields["files"], list):
            fields["files"] = json.dumps(fields["files"])
        if "result" in fields and isinstance(fields["result"], dict):
            fields["result"] = json.dumps(fields["result"])
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [task_id]
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                f"UPDATE tasks SET {sets} WHERE task_id=?", vals)
            return cur.rowcount > 0

    def get_task(self, task_id: str) -> dict | None:
        """Return one task record or None."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if not row:
            return None
        t = dict(row)
        # Deserialize files/result for convenience
        for k in ("files", "result"):
            if t.get(k):
                try:
                    t[k + "_parsed"] = json.loads(t[k])
                except (json.JSONDecodeError, TypeError):
                    t[k + "_parsed"] = None
            else:
                t[k + "_parsed"] = None if k == "result" else []
        return t

    def list_tasks(self, mission_id: str = "", status: str = "",
                   assigned_to: str = "") -> list[dict]:
        """List tasks with optional filters. Most recent first."""
        clauses = []
        params: list = []
        if mission_id:
            clauses.append("mission_id=?")
            params.append(mission_id)
        if status:
            clauses.append("status=?")
            params.append(status)
        if assigned_to:
            clauses.append("assigned_to=?")
            params.append(assigned_to.upper())
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT * FROM tasks{where} ORDER BY created_at DESC",
                params,
            ).fetchall()
        out = []
        for r in rows:
            t = dict(r)
            for k in ("files", "result"):
                if t.get(k):
                    try:
                        t[k + "_parsed"] = json.loads(t[k])
                    except (json.JSONDecodeError, TypeError):
                        t[k + "_parsed"] = None
                else:
                    t[k + "_parsed"] = None if k == "result" else []
            out.append(t)
        return out

    def worker_load(self, worker_id: str) -> int:
        """Load score for one worker: pending+delivered inbox + busy flag.

        Used by leader to pick the least-busy worker (Decision #6: route
        by load, not capability).
        """
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM messages "
                "WHERE to_agent=? AND status IN ('pending','delivered')",
                (worker_id.upper(),),
            ).fetchone()
            inbox = row["n"] if row else 0
            agent = conn.execute(
                "SELECT current_task FROM agents WHERE name=?",
                (worker_id.upper(),),
            ).fetchone()
        busy = 1 if (agent and agent["current_task"]) else 0
        return inbox + busy

    def stats(self) -> dict:
        with closing(self._connect()) as conn:
            msgs = conn.execute(
                "SELECT to_agent, status, COUNT(*) AS n FROM messages "
                "GROUP BY to_agent, status"
            ).fetchall()
            agents = conn.execute(
                "SELECT name, status FROM agents"
            ).fetchall()
        inbox: dict[str, dict] = {}
        for r in msgs:
            inbox.setdefault(r["to_agent"], {})[r["status"]] = r["n"]
        return {
            "db": str(self.db_path),
            "me": self.agent_id,
            "inbox": inbox,
            "agents": {a["name"]: a["status"] for a in agents},
        }


    def sweep_stale(
        self, stale_delivered_s: int = 120, stale_agent_s: int = 90
    ) -> dict:
        """Watchdog pass used by qwenmesh.monitor.

        - Marks agents offline when their heartbeat is stale.
        - Re-queues 'delivered' messages whose target agent is still
          online (the agent crashed mid-processing, so retry).
        """
        now = datetime.now(timezone.utc)

        def parse(ts: str | None):
            if not ts:
                return None
            try:
                return datetime.strptime(
                    ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
            except ValueError:
                return None

        requeued: list[str] = []
        offline: list[str] = []
        with closing(self._connect()) as conn, conn:
            agents = {r["name"]: dict(r) for r in
                      conn.execute("SELECT * FROM agents").fetchall()}
            for name, a in agents.items():
                last = parse(a["last_seen"])
                if (a["status"] == "online" and last
                        and (now - last).total_seconds() > stale_agent_s):
                    conn.execute(
                        "UPDATE agents SET status='offline' WHERE name=?",
                        (name,))
                    offline.append(name)
                    agents[name]["status"] = "offline"
            
            # Phase 8: Graceful degradation - reassign pending tasks from offline agents
            if offline:
                for offline_agent in offline:
                    # Find all pending messages assigned to this offline agent
                    pending_rows = conn.execute(
                        "SELECT msg_id, from_agent, to_agent, msg_type, "
                        "priority, mission_id, payload, created_at "
                        "FROM messages WHERE to_agent=? AND status='pending'",
                        (offline_agent,),
                    ).fetchall()
                    
                    for row in pending_rows:
                        # Reset to pending so other agents can pick it up
                        # Clear any delivered_at timestamp
                        conn.execute(
                            "UPDATE messages SET status='pending', "
                            "delivered_at=NULL WHERE msg_id=?",
                            (row["msg_id"],),
                        )
                        requeued.append(row["msg_id"])
                        log.info(
                            "task %s reassigned from offline agent %s",
                            row["msg_id"], offline_agent
                        )
            rows = conn.execute(
                "SELECT msg_id, to_agent, delivered_at, failures "
                "FROM messages WHERE status='delivered'").fetchall()
            for r in rows:
                dt = parse(r["delivered_at"])
                if not dt or (now - dt).total_seconds() <= stale_delivered_s:
                    continue
                target = agents.get(r["to_agent"])
                if target and target["status"] == "online":
                    new_failures = (r["failures"] or 0) + 1
                    if new_failures >= MAX_NACK_FAILURES:
                        # Move to dead-letter queue
                        msg_row = conn.execute(
                            "SELECT * FROM messages WHERE msg_id=?",
                            (r["msg_id"],),
                        ).fetchone()
                        if msg_row:
                            conn.execute(
                                "INSERT OR REPLACE INTO dead_letter "
                                "(msg_id, from_agent, to_agent, msg_type, "
                                "priority, mission_id, payload, failures, "
                                "reason, created_at, failed_at) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                (msg_row["msg_id"], msg_row["from_agent"],
                                 msg_row["to_agent"], msg_row["msg_type"],
                                 msg_row["priority"], msg_row["mission_id"],
                                 msg_row["payload"], new_failures,
                                 "stuck delivered (crash recovery)",
                                 msg_row["created_at"], _utcnow()),
                            )
                            conn.execute(
                                "DELETE FROM messages WHERE msg_id=?",
                                (r["msg_id"],),
                            )
                        log.warning(
                            "message %s dead-lettered (stuck, %d failures)",
                            r["msg_id"], new_failures)
                    else:
                        conn.execute(
                            "UPDATE messages SET status='pending', "
                            "delivered_at=NULL, failures=? WHERE msg_id=?",
                            (new_failures, r["msg_id"]))
                    requeued.append(r["msg_id"])
        return {"requeued": requeued, "offline": offline}

    # ------------------------------------------------ Phase 8: Graceful Degradation

    def reassign_offline_agent_tasks(self) -> list[dict]:
        """Reassign pending tasks from offline agents to available online agents.

        This is called by the monitor when agents go offline. It:
        1. Finds all pending messages for offline agents
        2. Resets them to 'pending' status so they can be picked up
        3. Returns a list of reassigned tasks with their details

        Returns:
            List of dicts with keys: msg_id, from_agent, original_to_agent,
            mission_id, task_id (extracted from payload)
        """
        reassigned = []
        with closing(self._connect()) as conn, conn:
            # Find all offline agents
            offline_agents = [
                row["name"] for row in conn.execute(
                    "SELECT name FROM agents WHERE status='offline'"
                ).fetchall()
            ]

            if not offline_agents:
                return reassigned

            # Find pending messages for each offline agent
            for agent in offline_agents:
                rows = conn.execute(
                    "SELECT msg_id, from_agent, to_agent, mission_id, payload "
                    "FROM messages WHERE to_agent=? AND status='pending'",
                    (agent,),
                ).fetchall()

                for row in rows:
                    # Extract task_id from payload if possible
                    task_id = None
                    try:
                        payload = json.loads(row["payload"])
                        task_id = payload.get("task_id")
                    except (json.JSONDecodeError, TypeError):
                        pass

                    # Reset to pending (clear any delivered_at)
                    conn.execute(
                        "UPDATE messages SET status='pending', "
                        "delivered_at=NULL WHERE msg_id=?",
                        (row["msg_id"],),
                    )

                    reassigned.append({
                        "msg_id": row["msg_id"],
                        "from_agent": row["from_agent"],
                        "original_to_agent": row["to_agent"],
                        "mission_id": row["mission_id"],
                        "task_id": task_id,
                    })

        return reassigned

    def get_pending_tasks_for_agent(self, agent_id: str) -> list[dict]:
        """Get all pending messages assigned to a specific agent.

        Useful for the mission controller to check if a task was reassigned.
        """
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT msg_id, from_agent, to_agent, msg_type, priority, "
                "mission_id, payload, created_at, status "
                "FROM messages WHERE to_agent=? AND status='pending' "
                "ORDER BY priority DESC, id ASC",
                (str(agent_id).upper(),),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_online_agents(self, kind: str | None = None) -> list[dict]:
        """List all online agents, optionally filtered by kind (python/qwen).

        Used by mission controller to find available agents for reassignment.
        """
        with closing(self._connect()) as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM agents WHERE status='online' AND kind=?",
                    (kind,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agents WHERE status='online'"
                ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------ Phase 8: Dead Letter Queue

    def list_dead_letters(self, limit: int = 100) -> list[dict]:
        """List messages in the dead-letter queue (most recent first)."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM dead_letter ORDER BY failed_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def revive_dead_letter(self, msg_id: str) -> bool:
        """Move a message from dead_letter back to messages as 'pending'.

        Resets failures to 0 so it gets a fresh chance.
        Returns True if the message was found and revived.
        """
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM dead_letter WHERE msg_id=?", (msg_id,),
            ).fetchone()
            if not row:
                return False
            conn.execute(
                "INSERT OR REPLACE INTO messages "
                "(msg_id, from_agent, to_agent, msg_type, priority, "
                " mission_id, payload, status, created_at, failures) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (row["msg_id"], row["from_agent"], row["to_agent"],
                 row["msg_type"], row["priority"], row["mission_id"],
                 row["payload"], "pending", row["created_at"], 0),
            )
            conn.execute(
                "DELETE FROM dead_letter WHERE msg_id=?", (msg_id,))
            log.info("dead-letter %s revived (re-queued as pending)", msg_id)
            return True

    def clear_dead_letters(self, older_than_s: int = 86400) -> int:
        """Delete old dead-letter entries to prevent DB bloat.

        Args:
            older_than_s: Only delete entries older than this many seconds
                          (default 24h). Use 0 to clear all.
        Returns count of deleted entries.
        """
        with closing(self._connect()) as conn, conn:
            if older_than_s <= 0:
                cur = conn.execute("DELETE FROM dead_letter")
            else:
                cutoff = (datetime.now(timezone.utc) -
                          timedelta(seconds=older_than_s)
                          ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                cur = conn.execute(
                    "DELETE FROM dead_letter WHERE failed_at < ?", (cutoff,))
            deleted = cur.rowcount
            if deleted:
                log.info("cleared %d dead-letter entr%s",
                         deleted, "y" if deleted == 1 else "ies")
            return deleted

    def dead_letter_count(self) -> int:
        """Return the total number of messages in the dead-letter queue."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM dead_letter").fetchone()
            return row["n"] if row else 0


def _count_by(rows: list, key: str) -> dict:
    out: dict = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0) + 1
    return out


# ============================================ Design Decision #9
# Structured Output Protocol: Parse worker results into normalized format.

def parse_structured_result(result) -> dict:
    """Parse a worker result into structured format (Design Decision #9).
    
    Handles multiple input formats:
    - dict with "status" key → validate/fill defaults
    - JSON string → parse and validate
    - Markdown-fenced JSON → extract and parse
    - Embedded JSON in prose → extract first {...} block
    - Free-form text → wrap in schema with raw text as summary
    
    Returns normalized dict with keys: status, summary, files_changed,
    key_findings, next_steps, _parsed (bool indicating parse success).
    """
    # Default structure
    default = {
        "status": "done",
        "summary": "",
        "files_changed": [],
        "key_findings": "",
        "next_steps": "",
        "_parsed": False
    }
    
    if result is None:
        return default
    
    # Case 1: Already a dict with status key
    if isinstance(result, dict) and "status" in result:
        normalized = dict(default)
        normalized.update(result)
        normalized["_parsed"] = True
        # Normalize status
        if normalized["status"] not in {"done", "partial", "failed"}:
            normalized["status"] = "done"
        # Ensure files_changed is a list
        if not isinstance(normalized["files_changed"], list):
            normalized["files_changed"] = []
        return normalized
    
    # Case 2: String input — try various parsing strategies
    if isinstance(result, str):
        text = result.strip()
        
        # Strategy A: Direct JSON parse
        try:
            parsed = json.loads(text)
            return parse_structured_result(parsed)  # Recurse with dict
        except (json.JSONDecodeError, TypeError):
            pass
        
        # Strategy B: Extract markdown-fenced JSON block
        import re
        fence_match = re.search(r'```(?:json)?\s*\n?(\{.*?\})\n?```', text, re.DOTALL)
        if fence_match:
            try:
                parsed = json.loads(fence_match.group(1))
                return parse_structured_result(parsed)
            except (json.JSONDecodeError, TypeError):
                pass
        
        # Strategy C: Extract first balanced {...} block
        brace_match = re.search(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', text)
        if brace_match:
            try:
                parsed = json.loads(brace_match.group(0))
                return parse_structured_result(parsed)
            except (json.JSONDecodeError, TypeError):
                pass
        
        # Strategy D: Free-form text — wrap in schema
        truncated = text[:500] if len(text) > 500 else text
        return {
            "status": "done",
            "summary": truncated,
            "files_changed": [],
            "key_findings": truncated,
            "next_steps": "",
            "_parsed": False
        }
    
    # Fallback: unknown type
    return default


# ============================================================== MCP
def build_mcp_server(bus: MessageBus):
    """Wrap the bus as an MCP stdio server (mcp SDK 2.x MCPServer API)."""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(
        name=f"mesh-bus-{bus.agent_id}",
        instructions=(
            "Qwen Mesh message bus. Use send_message to talk to other "
            "agents, receive_messages to read your inbox, and ack after "
            "processing each message."
        ),
    )

    @server.tool()
    def send_message(
        to_agent: str,
        payload: str,
        msg_type: str = "task",
        priority: int = 0,
        mission_id: str = "",
    ) -> str:
        """Send a message to another mesh agent. Use JSON text in payload
        for structured data. msg_type: task|result|report|control|chat."""
        msg_id = bus.send(
            to_agent,
            payload,
            msg_type=msg_type,
            priority=priority,
            mission_id=mission_id or None,
        )
        return json.dumps({"status": "sent", "msg_id": msg_id})

    @server.tool()
    def receive_messages(limit: int = 10) -> str:
        """Fetch MY pending inbox messages (marks them delivered)."""
        return json.dumps(bus.receive(limit=limit), default=str)

    @server.tool()
    def ack_message(msg_id: str) -> str:
        """Confirm a message was fully processed."""
        return json.dumps({"acked": bus.ack(msg_id), "msg_id": msg_id})

    @server.tool()
    def mission_status(mission_id: str) -> str:
        """Show all traffic and state for one mission."""
        return json.dumps(bus.mission_status(mission_id), default=str)

    @server.tool()
    def list_agents() -> str:
        """List registered mesh agents and their online status."""
        return json.dumps(bus.list_agents(), default=str)

    @server.tool()
    def bus_stats() -> str:
        """Per-agent inbox counts and agent states."""
        return json.dumps(bus.stats(), default=str)

    # ----------------------------------------------------- lock tools
    # Design Decision #8: MCP-exposed file locking so agents (esp. the
    # Phase 6 leader) can manage lock state via tool calls.

    @server.tool()
    def acquire_lock(path: str, ttl_seconds: float = 300.0,
                     task_id: str = "") -> str:
        """Acquire a file lock (crash-safe via TTL, default 5 min).
        Returns {"ok": true/false, "path": ...}."""
        return json.dumps({
            "ok": bus.acquire_lock(path, ttl_seconds=ttl_seconds,
                                   task_id=task_id),
            "path": path,
            "holder": bus.agent_id,
        })

    @server.tool()
    def release_lock(path: str) -> str:
        """Release a file lock I hold. Fails if someone else holds it."""
        return json.dumps({
            "ok": bus.release_lock(path), "path": path,
        })

    @server.tool()
    def break_lock(path: str) -> str:
        """Force-release any lock on path (leader circuit-breaker)."""
        return json.dumps({
            "ok": bus.break_lock(path), "path": path,
        })

    @server.tool()
    def list_locks() -> str:
        """List all active (non-expired) file locks on the mesh."""
        return json.dumps(bus.list_locks(), default=str)

    @server.tool()
    def check_lock(path: str) -> str:
        """Inspect one file's lock status (null if free)."""
        return json.dumps(bus.check_lock(path), default=str)

    # ------------------------------------------------- result parsing
    # Design Decision #9: MCP-exposed structured result parser so the
    # leader can normalize worker outputs before synthesizing them.

    @server.tool()
    def parse_result(result: str) -> str:
        """Parse a worker's result (free-text, JSON, or markdown-fenced)
        into a structured format with fields: status, summary,
        files_changed, key_findings, next_steps, _parsed.
        Use this to normalize worker outputs before synthesis."""
        parsed = parse_structured_result(result)
        return json.dumps(parsed, default=str)

    # ----------------------------------------- knowledge base tools
    # Design Decision #12: MCP-exposed shared knowledge blackboard so
    # workers can post discoveries and the leader can inject context.

    @server.tool()
    def post_knowledge(key: str, value: str, tags: str = "") -> str:
        """Post a discovery to the shared blackboard (upsert by key).
        Example: post_knowledge("auth_strategy", "JWT (HS256)", "auth,api")."""
        return json.dumps({
            "ok": bus.post_knowledge(key, value, tags=tags),
            "key": key, "source": bus.agent_id,
        })

    @server.tool()
    def read_knowledge(key: str) -> str:
        """Read one knowledge entry by key. Returns null if not found."""
        return json.dumps(bus.get_knowledge(key), default=str)

    @server.tool()
    def list_knowledge(pattern: str = "", tags: str = "",
                       limit: int = 100) -> str:
        """List knowledge entries. pattern is SQL LIKE on key (e.g. '%auth%').
        tags is a substring match. Most recently updated first."""
        return json.dumps(
            bus.list_knowledge(pattern=pattern, tags=tags, limit=limit),
            default=str)

    @server.tool()
    def delete_knowledge(key: str, force: bool = False) -> str:
        """Delete a knowledge entry. By default only the original source
        can delete it; force=True lets the leader override."""
        return json.dumps({
            "ok": bus.delete_knowledge(key, force=force), "key": key,
        })

    @server.tool()
    def knowledge_summary(max_entries: int = 20, max_chars: int = 2000) -> str:
        """Get a compact summary of the shared blackboard, suitable for
        injecting into a new task prompt context."""
        return json.dumps({
            "summary": bus.knowledge_summary(
                max_entries=max_entries, max_chars=max_chars),
            "count": len(bus.list_knowledge(limit=max_entries)),
        })

    # ----------------------------------------- leader coordination tools
    # Phase 6: Task assignment + result aggregation via MCP so the Qwen
    # leader (Agent C) can coordinate deterministically.

    @server.tool()
    def assign_task(prompt: str, files: str = "", mission_id: str = "",
                    priority: int = 0, context: str = "",
                    task_id: str = "") -> str:
        """Assign a task to the least-busy online worker (Decision #6).
        files: comma-separated list of paths (checked for lock conflicts).
        context: JSON string of additional context to inject.
        Returns {status, task_id, assigned_to, load} or {status: 'queued'}
        if files are locked."""
        from .leader import MeshLeader
        leader = MeshLeader(bus.agent_id, bus)
        files_list = [f.strip() for f in files.split(",") if f.strip()]
        ctx = json.loads(context) if context else None
        res = leader.assign_task(
            prompt=prompt, files=files_list, mission_id=mission_id,
            priority=priority, context=ctx,
            task_id=task_id or None)
        return json.dumps(res, default=str)

    @server.tool()
    def collect_results(timeout: float = 30.0, mission_id: str = "") -> str:
        """Collect and process incoming result messages (Decision #9).
        Parses structured results, releases locks on files_changed,
        posts key_findings to blackboard. Returns list of normalized results."""
        from .leader import MeshLeader
        leader = MeshLeader(bus.agent_id, bus)
        results = leader.collect_results(timeout=timeout, mission_id=mission_id)
        return json.dumps(results, default=str)

    @server.tool()
    def aggregate_mission(mission_id: str) -> str:
        """Aggregate all task results for a mission into a summary.
        Returns {mission_id, total, done, partial, failed, status,
        files_changed, key_findings, next_steps, tasks}.
        Also updates mission status in the missions table."""
        from .leader import MeshLeader
        leader = MeshLeader(bus.agent_id, bus)
        summary = leader.aggregate_mission(mission_id)
        return json.dumps(summary, default=str)

    @server.tool()
    def list_tasks(mission_id: str = "", status: str = "",
                   assigned_to: str = "") -> str:
        """List task records with optional filters. Most recent first."""
        return json.dumps(
            bus.list_tasks(mission_id=mission_id, status=status,
                          assigned_to=assigned_to),
            default=str)

    @server.tool()
    def worker_loads() -> str:
        """Return load score for each online worker (pending+delivered + busy).
        Used to see who's least busy before assigning tasks."""
        agents = bus.list_agents()
        loads = {}
        for a in agents:
            if a.get("role") == "worker" and a.get("status") == "online":
                loads[a["name"]] = bus.worker_load(a["name"])
        return json.dumps(loads)

    # ----------------------------------------- Phase 8: Smart Routing & Batch

    @server.tool()
    def pick_worker(strategy: str = "least_busy", kind: str = "") -> str:
        """Pick a worker using smart routing strategies.
        
        Strategies:
            - least_busy: Pick worker with lowest load (default)
            - round_robin: Cycle through workers in order
            - random: Pick a random worker
        
        kind: Optional filter by agent kind ("python" or "qwen")
        Returns {worker: "name"} or {worker: null, reason: "..."}
        """
        from .leader import MeshLeader
        leader = MeshLeader(bus.agent_id, bus)
        worker = leader.pick_worker(
            strategy=strategy,
            kind=kind if kind else None
        )
        if worker:
            return json.dumps({"worker": worker, "strategy": strategy})
        return json.dumps({"worker": None, "reason": "no eligible workers"})

    @server.tool()
    def retry_task(task_id: str, hint: str = "",
                   max_attempts: int = 3, strategy: str = "least_busy") -> str:
        """Retry a failed/partial task with optional feedback hint.
        
        The hint is appended to the prompt so the worker knows what to fix.
        Attempts are tracked; stops at max_attempts.
        
        Example: retry_task("t_abc123", hint="API returned 401 - check auth")
        """
        from .leader import MeshLeader
        leader = MeshLeader(bus.agent_id, bus)
        result = leader.retry_task(
            task_id=task_id, hint=hint,
            max_attempts=max_attempts, strategy=strategy
        )
        return json.dumps(result, default=str)

    @server.tool()
    def dispatch_batch(tasks_json: str, mission_id: str = "",
                       strategy: str = "least_busy") -> str:
        """Dispatch multiple tasks at once with smart routing.
        
        tasks_json: JSON array of task objects. Each task has:
            - prompt (str, required)
            - files (list, optional)
            - priority (int, optional, default 0)
            - context (dict, optional)
            - task_id (str, optional, auto-generated if missing)
        
        Example: '[{"prompt": "Build feature X"}, {"prompt": "Write tests"}]'
        
        Returns summary with dispatched/queued/skipped counts and load changes.
        """
        from .leader import MeshLeader
        leader = MeshLeader(bus.agent_id, bus)
        try:
            tasks = json.loads(tasks_json)
        except (json.JSONDecodeError, TypeError):
            return json.dumps({"error": "invalid tasks_json"})
        result = leader.dispatch_batch(
            tasks=tasks, mission_id=mission_id, strategy=strategy
        )
        return json.dumps(result, default=str)

    # ----------------------------------------- Phase 8: Dead Letter Queue tools

    @server.tool()
    def dead_letter_list(limit: int = 50) -> str:
        """List messages in the dead-letter queue (failed after MAX_NACK_FAILURES).
        Most recent first. Use dead_letter_revive to retry a message."""
        return json.dumps(bus.list_dead_letters(limit=limit), default=str)

    @server.tool()
    def dead_letter_revive(msg_id: str) -> str:
        """Move a dead-letter message back to pending (resets failure count).
        Use this after investigating why a message kept failing."""
        return json.dumps({
            "ok": bus.revive_dead_letter(msg_id), "msg_id": msg_id,
        })

    @server.tool()
    def dead_letter_clear(older_than_hours: int = 24) -> str:
        """Clear old dead-letter entries to prevent DB bloat.
        Default: entries older than 24h. Use 0 to clear all."""
        older_than_s = older_than_hours * 3600
        deleted = bus.clear_dead_letters(older_than_s=older_than_s)
        return json.dumps({"deleted": deleted, "remaining": bus.dead_letter_count()})

    return server


def selftest(db_path: Path) -> int:
    """In-process sanity test: two agents exchanging messages."""
    a = MessageBus("A", db_path=db_path)
    b = MessageBus("B", db_path=db_path)
    a.register("leader", "python")
    b.register("worker", "python")
    mid = a.send("B", json.dumps({"task": "write one line"}), mission_id="SELFTEST")
    got = b.receive()
    assert len(got) == 1 and got[0]["msg_id"] == mid, "delivery failed"
    assert b.ack(mid), "ack failed"
    assert b.receive() == [], "inbox should be empty after ack"
    st = a.mission_status("SELFTEST")
    assert st["counts"].get("acked") == 1, "mission status wrong"
    print("[SELFTEST] PASS  msg:", mid, "| stats:", a.stats()["inbox"])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Qwen Mesh v2 message bus")
    parser.add_argument("--agent-id", required=True, help="Identity, e.g. A")
    parser.add_argument("--db", default=None, help="Override DB path")
    parser.add_argument("--selftest", action="store_true",
                        help="Run in-process test then exit")
    args = parser.parse_args()
    db_path = Path(args.db) if args.db else DB_PATH
    if args.selftest:
        return selftest(db_path)
    bus = MessageBus(args.agent_id, db_path=db_path)
    # The stdio MCP server only ever runs inside a Qwen Desktop agent,
    # so kind is truthfully "qwen".  role is left None so an existing
    # role (e.g. C=leader, set by QwenWorker.start()) is preserved
    # instead of being reset to "worker" on every app restart.
    bus.register(kind="qwen")
    server = build_mcp_server(bus)
    log.info("mesh-bus MCP server for agent %s starting (stdio)", bus.agent_id)
    asyncio.run(server.run_stdio_async())
    return 0


if __name__ == "__main__":
    sys.exit(main())
