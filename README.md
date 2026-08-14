# Qwen Mesh v2

Python-native multi-agent mesh. Agents coordinate through a SQLite
message bus and execute work by calling **MCP servers directly from
Python** — no Electron, no CDP, no UI automation for deterministic
tasks. Qwen Desktop instances can be added later as *reasoning* agents
(Phase 5); everything up to that point runs 100% in Python.

```
                 ┌──────────────────────────────┐
                 │   mission_controller (CTRL)  │  YAML mission → DAG
                 └──────────────┬───────────────┘
                                │ send / receive (SQLite)
                 ┌──────────────┴───────────────┐
                 │        mesh_bus (WAL)         │  data/mesh_bus.db
                 └──────────────┬───────────────┘
              ┌─────────────────┼──────────────────┐
              ▼                 ▼                  ▼
      ┌──────────────┐  ┌──────────────┐   ┌──────────────┐
      │ PythonAgent  │  │ PythonAgent  │   │ QwenAgent    │
      │ PW1 (worker) │  │ PW2 (worker) │   │ (Phase 5)    │
      └──────┬───────┘  └──────────────┘   └──────────────┘
             │ MCP stdio (JSON-RPC)
             ▼
      ┌──────────────────────┐     ┌──────────────────────┐
      │  desktop_commander   │ ... │  any other MCP server │
      └──────────────────────┘     └──────────────────────┘
      monitor.py sweeps the bus: requeues stuck messages,
      marks stale agents offline, flags hung missions.
```

## Requirements

- Windows (tested), Python 3.11+
- Node.js (for the `desktop-commander` MCP server)
- Project venv: `.venv` — **always use `.venv\Scripts\python.exe`**
  (system `python`/`py` launchers are broken on this machine)

Setup (already done on this machine):

```powershell
cd C:\Users\RAJEEV KUMAR\QwenMeshV2
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Quick start

```powershell
cd C:\Users\RAJEEV KUMAR\QwenMeshV2
$py = ".\.venv\Scripts\python.exe"

# 1. start a deterministic worker (keep this terminal open)
& $py -m qwenmesh.python_agent --agent-id PW1

# 2. in another terminal: run the sample mission
& $py -m qwenmesh.meshctl mission run missions/sample_deterministic.yaml

# 3. inspect
& $py -m qwenmesh.meshctl status
& $py -m qwenmesh.meshctl mission list
```

## meshctl commands

| Command | What it does |
|---|---|
| `meshctl status` | Bus stats, agent states, recent missions |
| `meshctl agents` | Registered agents + heartbeat status |
| `meshctl send --to A --text '{...}' [--type chat\|task\|...]` | Send a message |
| `meshctl read --agent A [--limit N] [--ack]` | Read an inbox |
| `meshctl mission run FILE.yaml [--python-agents PW1,PW2]` | Run a YAML mission |
| `meshctl mission list` | Mission definitions + past runs |
| `meshctl mission status MISSION_ID` | Full message traffic for a mission |
| `meshctl monitor [--once] [--interval 15]` | Watchdog loop |

All commands are also plain modules:
`python -m qwenmesh.meshctl <command>`.

## Running a long-lived mesh

```powershell
# worker pool (one terminal each)
& $py -m qwenmesh.python_agent --agent-id PW1
& $py -m qwenmesh.python_agent --agent-id PW2

# watchdog (re-queues stuck messages, detects offline agents)
& $py -m qwenmesh.monitor --interval 15

# expose the bus itself as an MCP server for agent A
# (lets patched Qwen agents talk to the mesh via MCP tools)
& $py -m qwenmesh.mesh_bus --agent-id A
```

## Mission YAML format

```yaml
name: "My Mission"
objective: "What success looks like"
timeout_seconds: 300
failure_policy:
  max_retries: 2
subtasks:
  - id: t1
    type: deterministic        # python worker
    action: write_file         # echo|read_file|write_file|list_directory|run_command|tool
    args: { path: "{{DATA_DIR}}\\out.txt", content: "hi" }
  - id: t2
    type: deterministic
    action: tool               # raw MCP tool call
    server: desktop_commander
    tool: read_file
    args: { path: "{{DATA_DIR}}\\out.txt" }
    depends_on: [t1]
  - id: t3
    type: reasoning            # Qwen agent (Phase 5)
    agent: A
    prompt: "Summarize the results"
    depends_on: [t2]
```

Path tokens expanded at load time: `{{PROJECT_ROOT}}`, `{{DATA_DIR}}`,
`{{MISSIONS_DIR}}`.

## Module reference

| Module | Role |
|---|---|
| `config.py` | Paths, MCP server registry (auto-detects cached desktop-commander) |
| `logger.py` | stderr console + daily file log (`data/logs/mesh_YYYYMMDD.log`) |
| `mcp_manager.py` | Spawns MCP servers as child processes, keeps stdio sessions alive, `call_tool()` (raises `ToolCallError` on tool errors) |
| `mesh_bus.py` | SQLite message bus + MCP-server wrapper (`send_message`, `receive_messages`, `ack_message`, `mission_status`, `list_agents`, `bus_stats`) |
| `python_agent.py` | Deterministic worker: bus task → MCP tool call → result message |
| `mission_controller.py` | YAML loader, dependency DAG validation (Kahn), dispatch, retries, `report.json` |
| `monitor.py` | Watchdog: requeue stuck messages, offline detection, stuck missions |
| `meshctl.py` | Terminal control center (see above) |

## Tests

```powershell
& $py tests\run_all.py
```

| Test | Covers |
|---|---|
| `test_mcp_manager.py` | stdio connect to desktop-commander, tool call, clean shutdown |
| `test_mesh_bus.py` | Bus API + full MCP stdio round-trip between two bus servers |
| `test_python_agent_e2e.py` | Leader → PW1 task → real file written → result back on bus |
| `test_mission_controller.py` | Full YAML mission: parallel writes → dependent listing → report.json |

## Status / roadmap

- [x] Phase 1 — MCP foundation (`mcp_manager`, config, logger, venv)
- [x] Phase 2 — SQLite message bus (`mesh_bus`)
- [x] Phase 3 — Python workers (`python_agent`) + E2E proof
- [x] Phase 4 — Mission controller (YAML DAG) + monitor + meshctl CLI
- [ ] Phase 5 — `qwen_agent.py`: settings.json `mcp_config` injection +
      CDP bridge so Qwen instances handle `type: reasoning` tasks
- [ ] Phase 6 — Qwen freeze/patch (pilot QwenG/QwenB, hosts + firewall
      telemetry blocking). Per agreement this always comes LAST and only
      touches Qwen install folders + the hosts file.

## Notes & gotchas

- **stdout is sacred**: any module run as an MCP stdio server logs to
  *stderr* only. Set `MESH_QUIET_CONSOLE=1` for file-only logging.
- `desktop_commander write_file` does **not** create parent dirs;
  `python_agent._prepare_write` handles it for mesh tasks.
- Bus DB uses SQLite WAL (`data/mesh_bus.db` + `-wal`/`-shm`); don't
  delete it while agents are running.
- mcp SDK 2.x here: no FastMCP; servers use
  `mcp.server.mcpserver.MCPServer` + `@server.tool()`.
