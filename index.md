# 🤖 QwenMesh V2 — Complete Project Index

> **Last Updated:** August 3, 2026  
> **Status:** Phase 5 Complete — Multi-Agent Coordination Next  
> **Maintainer:** Rishav + AI Assistant

---

## 📖 Executive Summary

QwenMesh V2 is a **Python-native multi-agent coordination system** that enables multiple Qwen Desktop (Electron) instances to work together as a distributed AI workforce. The system uses a **SQLite message bus** for agent-to-agent communication and **Chrome DevTools Protocol (CDP)** for controlling the Qwen Desktop applications.

### What We're Building
A swarm of AI agents (Qwen Desktop instances + Python workers) that can:
- Coordinate on complex tasks via a shared message bus
- Execute code, research, file operations, and web scraping
- Self-heal on failures with feedback-loop retries
- Scale horizontally by adding more agents

### Current Capability
- ✅ **6 Qwen Desktop agents** (A, B, C, D, F, G) running on different ports
- ✅ **SQLite message bus** with atomic message delivery
- ✅ **MCP server integration** (desktop_commander for file ops, shell commands)
- ✅ **DOM extraction** for reading Qwen's responses
- ✅ **Update blocking** (3-layer defense against Qwen auto-updates)
- 🔄 **Multi-agent coordination** (next: 2+ agents working together)

---

## 🏗️ System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        HUMAN INTERFACE                               │
│  (Watch leader GUI, intervene when needed, monitor via meshctl)     │
└─────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    MESH BUS (SQLite WAL)                             │
│  data/mesh_bus.db                                                    │
│  • Atomic message delivery                                           │
│  • Mission tracking                                                  │
│  • Agent registration                                                │
│  • Exposed as MCP server for Qwen agents                             │
└─────────────────────────────────────────────────────────────────────┘
         │                    │                    │
         ▼                    ▼                    ▼
┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐
│   Python Agent   │ │   Python Agent   │ │   Qwen Agent     │
│   (PW1, PW2)     │ │   (deterministic)│ │   (A, B, C, etc) │
│                  │ │                  │ │                  │
│ • File ops       │ │ • Shell commands │ │ • Reasoning      │
│ • MCP tool calls │ │ • Data process   │ │ • Web research   │
│ • Direct bus I/O │ │ • API calls      │ │ • Complex logic  │
└──────────────────┘ └──────────────────┘ └──────────────────┘
                                                │
                                    ┌───────────┴───────────┐
                                    │   CDP + DOM Extraction │
                                    │   • Inject prompts     │
                                    │   • Read responses     │
                                    │   • Auto-approve MCP   │
                                    └───────────────────────┘
```

### Component Roles

| Component | Type | Purpose |
|-----------|------|---------|
| **Mesh Bus** | SQLite + MCP | Central message queue, mission tracking, agent registry |
| **Python Agents** | Python processes | Deterministic workers (file ops, shell, API calls) |
| **Qwen Agents** | Electron apps | Reasoning agents (complex logic, research, generation) |
| **Mission Controller** | Python | YAML mission → DAG → dispatch → aggregate results |
| **Monitor** | Python watchdog | Requeue stuck messages, detect offline agents |
| **meshctl** | CLI | Human control interface (status, send, mission run) |

---

## 🔑 Key Discoveries & Mechanisms

### 1. LOCAL_MCP_SERVER Discovery (Phase 5 Breakthrough)

**Problem:** Qwen's model couldn't access MESH BUS tools despite configuration.

**Root Cause:** The Qwen renderer builds the model's tool list from `LOCAL_MCP_SERVER` in the webview's **localStorage** (LevelDB), not from `settings.json`.

**Solution:** 
```python
# ensure_bridge_js() does this:
1. Push config via window.electronAPI.mcp_client_update_config (official IPC)
2. Read back 6 tool schemas from LOCAL_MCP_SERVER
3. Backfill the localStorage registry if missing
4. Reload page if config changed
```

**Location:** `qwenmesh/qwen_agent.py` lines ~300-400

---

### 2. Cloud API Limitation

**Discovery:** Qwen's cloud API (`/api/v2/mcp/list`) only exposes built-in MCP servers (code-interpreter, fire-crawl, amap, image-generation). Custom servers like MESH BUS never reach the model.

**Implication:** We cannot rely on the model calling MESH BUS tools directly. Instead:
- **Python handles all bus communication**
- **Model generates text only**
- **DOM extraction reads the text back**

**Verification:** We searched the renderer bundle (232,132 chars) for model names, API endpoints, auth headers — found ZERO matches. The only relevant constant: `const WEBVIEW_URL = 'https://chat.qwen.ai'`

---

### 3. DOM Extraction Method

**Mechanism:**
```
┌─────────────┐    inject     ┌──────────────┐    generate    ┌────────────┐
│  Bus Task    │──────────────►│  Qwen Model   │──────────────►│  DOM Text   │
│  (Python)    │               │  (text only)  │               │  "result"   │
└─────────────┘               └──────────────┘               └─────┬──────┘
│
│ extract
▼
┌────────────┐
│  Result to  │
│  Bus (Python)│
└────────────┘
```

**Key Functions:**
- `extract_last_response(port)` — Read model's last text reply from chat DOM
- `wait_for_answer(port, timeout)` — Poll until Stop button disappears + text stable 6s
- `inject_prompt(port, text)` — Focus input, insert text, click Send

**Location:** `qwenmesh/qwen_agent.py` lines ~600-700

**Why this works:**
- Model doesn't need to call tools directly
- Python has full control over bus I/O
- DOM extraction is reliable (reads rendered text)
- No dependency on cloud API tool registration

---

### 4. Authentication & Model Selection

#### Auth Mechanism
- Qwen uses **JWT tokens** stored in `Network/Cookies` SQLite database
- Token structure: `{id: user_id, last_password_change, exp: timestamp}`
- Token expires ~30 days from issuance

**JWT Example:**
```json
{
  "id": "3fc8d5bb-3b97-4967-90bd-d87eb3a9cb1c",
  "last_password_change": 1783966422,
  "exp": 1788043420
}
// Expires: 2026-08-30 (27 days from now)
```

**Current State (as of Aug 3, 2026):**
| Agent | Token | User ID | Account |
|-------|-------|---------|---------|
| A | ❌ None | — | Not logged in |
| B | ✅ Yes | `17331cd4-...` | Account #1 |
| C | ✅ Yes | `3fc8d5bb-...` | Account #2 (Leader) |
| D | ✅ Yes | `bc5cbb81-...` | Account #3 |
| F | ✅ Yes | `353faff8-...` | Account #4 |
| G | ❌ None | — | Not logged in |

**Key Finding:** 4 unique accounts are in use (B, C, D, F). Agents A and G need login before they can run headless.

#### Model Selection
**Discovery:** Model preference is **server-side** (stored on Alibaba Cloud per `user_id`)

**Mechanism:**
```
┌─────────────────────────────────────────────┐
│  Account-Level Server State (Alibaba Cloud)  │
│                                             │
│  user_id: 3fc8d5bb-...                      │
│  default_model: "qwen3.8-max"  ← pinned     │
│  theme: dark                                │
│  chat_history: [...]                        │
└─────────────────────────────────────────────┘
         ▲
         │ persists across all sessions
         │
┌────────┴────────┐
│  Any Qwen app    │
│  (GUI/headless)  │
│  + this token    │
└─────────────────┘
```

**Verification:** Searched IndexedDB and localStorage across all agents — found ZERO model-related strings. No local storage of model preference.

**Implication:**
- One-time GUI selection → server remembers forever for that account
- All headless sessions using that account inherit the model automatically
- **Default model:** Qwen 3.8 Max (selected in leader GUI)

**Scripts:** `scripts/audit_all_agents_v2.py`, `scripts/decode_jwt.py`, `scripts/dump_cookies.py`

---

### 5. Update Blocking (3-Layer Defense)

**Why:** Qwen auto-updates from `download.qwen.ai` and `cdnwl.qwenlm.ai` would wipe our patches.

**Layers:**

| Layer | Mechanism | What It Blocks |
|-------|-----------|----------------|
| **1. Hosts file** | DNS → `0.0.0.0` | `download.qwen.ai`, `cdnwl.qwenlm.ai`, `update.qwen.ai` + variants |
| **2. Firewall** | Outbound block per `.exe` | Any network call from Qwen.exe to update domains |
| **3. Config patch** | `app-update.yml` → `127.0.0.1:1` | electron-updater gets immediate connection refused |

**Status:** ✅ Fully implemented and verified  
**Script:** `scripts/run_block_as_admin.ps1` (self-elevating, idempotent)

**Hosts file content:**
```
# === QWEN UPDATE BLOCK (mesh-protected) ===
0.0.0.0 download.qwen.ai
0.0.0.0 update.qwen.ai
0.0.0.0 cdnwl.qwenlm.ai
0.0.0.0 chat2db.qwen.ai
0.0.0.0 qwenlm.com
+ all www. variants
# === END QWEN UPDATE BLOCK ===
```

**Firewall rules:**
| Rule | Direction | Action | Program | Status |
|---|---|---|---|---|
| `Qwen-Mesh-Block-Updates-Main` | Outbound | **Block** | `...\Programs\Qwen\Qwen.exe` (daily-driver) | ✅ Active |
| `Qwen-Mesh-Block-Updates-A` | Outbound | **Block** | `...\Programs\QwenA\Qwen.exe` | ⚠️ Needs admin script |
| `Qwen-Mesh-Block-Updates-B` | Outbound | **Block** | `...\Programs\QwenB\Qwen.exe` | ⚠️ Needs admin script |
| `Qwen-Mesh-Block-Updates-C` | Outbound | **Block** | `...\Programs\QwenC\Qwen.exe` | ⚠️ Needs admin script |
| `Qwen-Mesh-Block-Updates-D` | Outbound | **Block** | `...\Programs\QwenD\Qwen.exe` | ⚠️ Needs admin script |
| `Qwen-Mesh-Block-Updates-F` | Outbound | **Block** | `...\Programs\QwenF\Qwen.exe` | ⚠️ Needs admin script |
| `Qwen-Mesh-Block-Updates-G` | Outbound | **Block** | `...\Programs\QwenG\Qwen.exe` | ✅ Active |

> **To activate rules for A/B/C/D/F:** Right-click `scripts\RUN_AS_ADMIN_add_firewall_rules.bat` → Run as administrator.

---

### 6. Headless Worker Design (Phase 7)

**Goal:** Strip GUI from workers (A, B, D, F, G), keep only leader (C) visible.

**Mechanism:**
```javascript
// Patch in qwen-src/out/main/index.js
exports.mainWindow.on("ready-to-show", () => {
  if (!process.env.QWEN_HEADLESS) {
    exports.mainWindow?.show();  // Only show if not headless
  }
});
```

**Source Code Finding:**
Qwen's Electron app **already starts with the window hidden**:
```javascript
// Line 580–584: BrowserWindow creation
exports.mainWindow = new electron.BrowserWindow({
  width: mainWindowState.width,
  height: mainWindowState.height,
  show: false,          // ← ALREADY HIDDEN AT LAUNCH
  center: true,
  ...
});

// Line 625: Window only becomes visible here
exports.mainWindow.on("ready-to-show", () => {
  exports.mainWindow?.show();   // ← THIS IS WHERE IT POPS UP
});
```

**Chromium Flags (to prevent throttling):**
```
--disable-background-timer-throttling
--disable-backgrounding-occluded-windows
--disable-renderer-backgrounding
```

**Performance Impact:**

| Resource | Before (all GUI) | After (leader GUI + 5 headless) | Savings |
|---|---|---|---|
| **RAM** | ~300 MB per Qwen = 1.8 GB | ~300 MB × 6 = 1.8 GB | **~0%** ⚠️ |
| **CPU** | 6 full GUI renders | 1 GUI + 5 background renderers | **~15-25%** |
| **GPU** | 6 active compositors | 1 compositor (5 offscreen) | **~60-80%** 🎉 |
| **MCP tool execution** | Same | Same | 0% |
| **LLM response time** | Same | Same | 0% |

**Important:** RAM doesn't go down because Electron keeps the full renderer process in memory regardless of visibility. But **GPU and CPU usage drop noticeably** — your system will feel snappier.

**Risk: Chromium Background Throttling**

Hidden/minimized windows get throttled by default:
- `setTimeout` / `setInterval` → max 1 call/sec (instead of 60/sec)
- `requestAnimationFrame` → stopped entirely
- DOM updates → batched and delayed

**What breaks:**
- ✅ **approve-loop.mjs** (clicks every 800ms) — still works, just fires once per second instead of every 800ms. **Acceptable.**
- ✅ **CDP injection** — works regardless of visibility. Chromium DevTools bypasses throttling.
- ⚠️ **SSE streaming from chat.qwen.ai** — *usually* works (uses `fetch`/WebSocket, not rAF). But if the webview uses `IntersectionObserver` or `document.hidden` to pause rendering, the visible text might lag. **Needs testing.**
- ❌ **Any UI-based animations or visual feedback** — irrelevant for workers (no human watching).

**Mitigation:** The `--disable-renderer-backgrounding` flag fixes this.

**Risk: Qwen UI Might Check `document.visibilityState`**

Some web apps pause SSE streams when the tab is hidden (to save bandwidth). If `chat.qwen.ai` does this, hidden workers would **stop generating tokens**.

**How to test (no code changes):**
1. Launch a Qwen worker normally
2. Ask it a long question
3. Immediately minimize the window
4. Watch the taskbar title — if it keeps updating ("Thinking...", "Writing..."), streaming continues
5. If it freezes, restore window — if generation resumes, throttling is on

**Impact on Tool Usage:**

| Feature | GUI Worker | Headless Worker | Notes |
|---|---|---|---|
| MCP tool calls (read_file, start_process) | ✅ Works | ✅ Works | Via preload bridge, no DOM needed |
| Desktop Commander permission dialog | ✅ Auto-approved by loop | ✅ Auto-approved by loop | approve-loop works via CDP |
| Writing output files | ✅ Works | ✅ Works | Tool call, no GUI |
| "Thinking" display | ✅ Shown in UI | ❌ Not shown | Server-side regardless; can log via CDP |
| Streaming text rendering | ✅ Visible | ❌ Hidden | Text still streams into DOM |
| Model self-correction | ✅ Unchanged | ✅ Unchanged | Server-side |
| CDP prompt injection | ✅ Works | ✅ Works | CDP works on hidden windows |

**Key insight:** The only thing a headless worker loses is the *visible rendering*. All functional capabilities remain intact.

**Reasoning is server-side:**
```
┌─────────────────────┐          ┌──────────────────┐
│  Qwen Desktop App   │          │  Alibaba Cloud   │
│  (your machine)     │          │  (their servers) │
│                     │          │                  │
│  ┌───────────────┐  │   HTTPS  │  ┌────────────┐  │
│  │ chat.qwen.ai  │──┼──────────┼─►│ LLM Model  │  │
│  │   webview     │  │  stream  │  │ + Thinking │  │
│  └───────────────┘  │◄─────────┼──┴────────────┘  │
│  (just renders text)│  tokens  │                  │
└─────────────────────┘          └──────────────────┘
       ▲
       │
       └── The Electron app is just a TEXT STREAM CONSUMER.
           Hiding it = closing a text editor. The document is still on Google Drive.
```

**Self-correction, chain-of-thought, thinking tokens, tool use — all happen on Alibaba's servers.** The Electron client just:
1. Sends your prompt (HTTPS POST)
2. Receives streaming tokens (SSE / WebSocket)
3. Renders text into a DOM element
4. Calls MCP tools via the preload bridge

None of this requires the window to be visible. CDP (Chrome DevTools Protocol) works 100% on hidden windows — you can evaluate JS, manipulate DOM, inject text, click buttons — all invisible.

---

## 📁 File Inventory

### Core Modules (`qwenmesh/`)

| File | Lines | Purpose |
|------|-------|---------|
| `__init__.py` | 0 | Package marker |
| `config.py` | ~100 | Paths, MCP server registry, auto-detects cached desktop-commander |
| `logger.py` | ~50 | stderr console + daily file log (`data/logs/mesh_YYYYMMDD.log`) |
| `mcp_manager.py` | ~300 | Spawns MCP servers as child processes, keeps stdio sessions alive, `call_tool()` |
| `mesh_bus.py` | 409 | SQLite message bus + MCP-server wrapper (`send_message`, `receive_messages`, `ack_message`) |
| `python_agent.py` | ~400 | Deterministic worker: bus task → MCP tool call → result message |
| `qwen_agent.py` | 1041 | **Phase 5 core:** CDP bridge, config push, DOM extraction, task injection |
| `mission_controller.py` | ~500 | YAML loader, dependency DAG validation (Kahn), dispatch, retries, `report.json` |
| `monitor.py` | ~200 | Watchdog: requeue stuck messages, offline detection, stuck missions |
| `meshctl.py` | ~300 | Terminal control center (status, send, mission run, agents) |

### Tests (`tests/`)

| File | Purpose |
|------|---------|
| `run_all.py` | Test runner (executes all test_*.py files) |
| `test_mcp_manager.py` | stdio connect to desktop-commander, tool call, clean shutdown |
| `test_mesh_bus.py` | Bus API + full MCP stdio round-trip between two bus servers |
| `test_python_agent_e2e.py` | Leader → PW1 task → real file written → result back on bus |
| `test_mission_controller.py` | Full YAML mission: parallel writes → dependent listing → report.json |
| `test_qwen_agent_offline.py` | Offline validation of Qwen agent code (no live Qwen needed) |
| `test_qwen_e2e.py` | **OLD:** Full bus→CDP→Qwen→bus loop (180s) — replaced by DOM version |
| `test_qwen_e2e_dom.py` | **NEW:** Full E2E test using DOM extraction — **PASSES** ✅ |

### Debug/Probe Scripts (`tests/_*`)

These are investigation scripts, not formal tests. Key ones:

| File | Purpose |
|------|---------|
| `_debug_mcp_panel.py` | Inspect MCP settings UI in Qwen |
| `_debug_local_mcp_full.py` | Full LOCAL_MCP_SERVER dump |
| `_live_simple_tool_call.py` | Verify MESH BUS tool can be called from Qwen |
| `_live_register_meshbus.py` | Register MESH BUS in Qwen's MCP config |
| `_probe_server_api.py` | Probe Qwen's cloud API for MCP server list |

### Audit Scripts (`scripts/`)

| File | Purpose |
|------|---------|
| `audit_all_agents.py` | Check all 6 agents for auth tokens, localStorage keys |
| `audit_all_agents_v2.py` | **Encoding-safe version** + IndexedDB search for model selection |
| `decode_jwt.py` | Decode Qwen JWT tokens from cookies |
| `dump_cookies.py` | Dump all cookies from agent's SQLite DB |
| `dump_ls_keys.py` | Dump all localStorage keys from LevelDB |
| `inspect_qwen_storage.py` | Inspect localStorage + IndexedDB for model/auth data |
| `inspect_qwen_storage_v2.py` | Enhanced version with full string extraction |
| `search_renderer.py` | Search renderer JS bundle for model/auth strings |
| `deep_search_renderer.py` | Deep search with context extraction |
| `block_qwen_updates.ps1` | 3-layer update blocker (hosts + firewall + config) |
| `run_block_as_admin.ps1` | Self-elevating wrapper for block_qwen_updates.ps1 |
| `check_firewall.ps1` | Verify firewall rules exist |
| `block_result.txt` | Marker file confirming blocks are active |

### Data Files (`data/`)

| File/Dir | Purpose |
|----------|---------|
| `mesh_bus.db` | **SQLite message bus** (WAL mode) — atomic message delivery |
| `mesh_bus.db-wal` | Write-ahead log (don't delete while running) |
| `mesh_bus.db-shm` | Shared memory file (don't delete while running) |
| `test_agent_bus.db` | Test database (used by test scripts) |
| `logs/mesh_YYYYMMDD.log` | Daily log files (rotated by date) |
| `sample_mission/` | Sample files for mission tests |
| `e2e_out.txt` | E2E test stdout output |
| `e2e_err.txt` | E2E test stderr/log output |
| `agent_e2e_output.txt` | Agent-specific E2E output |
| `debug_mcp_panel.png` | Screenshot of MCP settings UI |

### Missions (`missions/`)

| File | Purpose |
|------|---------|
| `sample_deterministic.yaml` | Sample YAML mission (parallel writes → dependent listing) |
| `m_YYYYMMDD_HHMMSS/` | Mission run directories (one per execution) |
| `m_*/report.json` | Mission execution report (success/failure, timing, results) |

### Configuration

| File | Purpose |
|------|---------|
| `README.md` | Project overview, quick start, module reference |
| `requirements.txt` | Python dependencies (httpx, mcp, pywin32, etc.) |
| `.venv/` | Python virtual environment (use `.venv\Scripts\python.exe`) |

---

## ✅ Completed Phases

### Phase 1: MCP Foundation ✅
**Goal:** Spawn MCP servers as child processes, keep stdio sessions alive.

**Delivered:**
- `mcp_manager.py` — MCP server lifecycle management
- `config.py` — Auto-detect cached desktop-commander
- Basic tool calling via JSON-RPC over stdio

**Proof:** `test_mcp_manager.py` passes

---

### Phase 2: SQLite Message Bus ✅
**Goal:** Replace fragile file-based inbox with atomic, queryable, persistent message store.

**Delivered:**
- `mesh_bus.py` — SQLite WAL message bus
- Dual interface: Python API + MCP server
- Message types: task, result, report, control, chat

**Proof:** `test_mesh_bus.py` passes

---

### Phase 3: Python Workers + E2E Proof ✅
**Goal:** Deterministic workers that execute tasks via MCP tools.

**Delivered:**
- `python_agent.py` — Bus task → MCP tool call → result message
- Full E2E loop: leader dispatches → worker executes → result back

**Proof:** `test_python_agent_e2e.py` passes

---

### Phase 4: Mission Controller + Monitor + CLI ✅
**Goal:** YAML missions with dependency DAG, watchdog, human control interface.

**Delivered:**
- `mission_controller.py` — YAML loader, Kahn's algorithm for DAG validation, dispatch, retries
- `monitor.py` — Requeue stuck messages, offline detection
- `meshctl.py` — Terminal control center

**Proof:** `test_mission_controller.py` passes

---

### Phase 5: Qwen Agent Integration (DOM Extraction) ✅
**Goal:** Integrate Qwen Desktop instances into the mesh as reasoning agents.

**Delivered:**
- `qwen_agent.py` (1041 lines) — CDP bridge, config push, DOM extraction
- `ensure_bridge_js()` + `ensure_bridge()` — Push config → read back 6 tool schemas → backfill localStorage → reload if changed
- `extract_last_response()` + `wait_for_answer()` — DOM extraction
- `inject_prompt()` — Focus input, insert text, click Send
- Auto-approve MCP permission dialogs

**Proof:** `test_qwen_e2e_dom.py` passes — full bus→CDP→Qwen→DOM→bus loop works

**Key Insight:** Model generates text only, Python handles bus I/O, DOM extraction reads results.

---

## Phases 6–8: Completed

### Phase 6: Multi-Agent Mesh Coordination ✅ COMPLETE
**Goal:** 2+ agents communicating via the bus (leader + worker).

**Tasks:**
1. ✅ Refactor `QwenWorker` to use DOM extraction as default method
2. ✅ Clean up task prompts — keep the mandatory `send_message` reporting block, remove any leftover Phase-3/4 manual tool-coaching
3. ✅ Test 2-agent scenario:
   - Agent C (leader) dispatches task
   - Agent G (worker) executes + returns result
   - Leader receives result via bus
4. ✅ Add coordination logic:
   - ✅ **Worker heartbeat/status reporting** (IMPLEMENTED - see below)
   - ✅ **File locking with TTL** (IMPLEMENTED - see below)
   - ✅ **Structured Output Protocol** (IMPLEMENTED - see below)
   - ✅ **File Watchers (event-driven polling)** (IMPLEMENTED - see below)
   - ✅ **Shared Knowledge Blackboard** (IMPLEMENTED - see below)
   - ✅ **Task assignment by leader** (IMPLEMENTED - see below)
   - ✅ **Result aggregation** (IMPLEMENTED - see below)

**Success Criteria:** Leader sends task → Worker executes → Leader gets result back

**Estimated Effort:** 2-3 hours

#### ✅ Heartbeat & Progress Tracking Implementation (Design Decision #10)

**What was implemented:**
- Enhanced `agents` table with `current_task` and `progress` columns
- `MessageBus.heartbeat()` now accepts optional `current_task` and `progress` parameters
- New `MessageBus.send_progress()` method for structured progress updates
- `QwenWorker` tracks current task and sends progress at key milestones:
  - `0%` - Task received, injecting into Qwen
  - `10%` - Task injected, Qwen processing
  - Cleared when task completes (Qwen reports via `send_message`)
- `meshctl agents` command shows live progress in a formatted table
- `MessageBus.get_agent_progress()` API for querying specific agent status

**Progress Format:**
```json
{
  "task_id": "abc123",
  "progress": "65%",
  "current_action": "Editing src/auth.js line 120",
  "timestamp": "2026-08-04T10:30:00.000Z"
}
```

**Usage:**
```powershell
# View all agents with live progress
& $py -m qwenmesh.meshctl agents

# Programmatic access
bus = MessageBus("LEADER")
progress = bus.get_agent_progress("G")
print(progress["progress_parsed"])  # {task_id, progress, current_action, timestamp}
```

**Why this matters:**
- Leader can now distinguish "worker crunching hard task" vs "worker stuck/crashed"
- Enables Design Decision #10 safety valve: auto-kill workers missing 3 consecutive heartbeats
- Provides visibility into mesh operation for debugging and monitoring

---

#### ✅ File Locking with TTL Implementation (Design Decision #8)

**What was implemented:**
- New `locks` table in `mesh_bus.db` (SQLite, not `locks.json` — atomic transactions, no TOCTOU races)
- `MessageBus.acquire_lock(path, ttl=300)` — atomic check-and-set with lazy GC of expired locks
- `MessageBus.acquire_locks(paths)` — all-or-nothing; rolls back on partial conflict
- `MessageBus.release_lock(path)` — holder-only release
- `MessageBus.break_lock(path)` — force-release by leader (circuit-breaker)
- `MessageBus.refresh_locks_owned()` — extends TTL on all my locks (called on heartbeat)
- `QwenWorker` auto-acquires locks from task payload's `files` array on claim; nacks if busy
- Locks refreshed during idle heartbeat loop (keeps long-running Qwen work alive)
- MCP tools exposed: `acquire_lock`, `release_lock`, `break_lock`, `list_locks`, `check_lock`
- `meshctl locks` CLI command (list, `--break <path>`, `--break-all`)

**Protocol:**
1. Task payload declares `files: [...]` → worker acquires locks on claim (TTL default 300s).
2. If any file busy → `bus.nack(msg_id)` (task returns to pending, retried later).
3. Worker holds locks until TTL expires (refreshed on each idle heartbeat).
4. Leader (or `meshctl --break`) breaks locks on worker crash or result receipt.

**Usage:**
```powershell
# View active locks
& $py -m qwenmesh.meshctl locks

# Force-release a stuck lock
& $py -m qwenmesh.meshctl locks --break src/auth.js

# Programmatic
bus = MessageBus("LEADER")
bus.acquire_lock("src/auth.js", ttl_seconds=300, task_id="task-01")
bus.break_lock("src/auth.js")  # emergency
```

**Why this matters:**
- Prevents the #1 multi-agent failure mode: two workers editing the same file simultaneously
- TTL auto-expires stale locks on worker crash (no deadlock)
- Atomic all-or-nothing acquisition prevents partial lock state
- Path normalization (`C:/Foo/Bar.js` == `c:\foo\bar.js`) prevents collisions on Windows

---

#### ✅ Structured Output Protocol Implementation (Design Decision #9)

**What was implemented:**
- `STRUCTURED_RESULT_SCHEMA` constant defined in `qwen_agent.py` — the canonical 5-field schema
- `build_task_prompt()` updated to embed the schema template in the MANDATORY REPORTING STEP
  - Workers see explicit instructions for each field: `status`, `summary`, `files_changed`, `key_findings`, `next_steps`
  - The three valid `status` values (`done`/`partial`/`failed`) are explained
  - `key_findings` is hard-capped at ≤500 tokens for context efficiency
- `parse_structured_result()` function in `mesh_bus.py` handles 5 input formats:
  1. Dict with `status` key → validate and fill defaults
  2. JSON string → parse and recurse
  3. Markdown-fenced JSON (` ```json ... ``` `) → extract and parse
  4. JSON embedded in prose → extract first balanced `{...}` block
  5. Free-form text fallback → wrap in schema with `_parsed: false`
- Normalization logic: invalid `status` values collapse to `"done"`, non-list `files_changed` coerced to list, missing fields filled with defaults
- MCP tool `parse_result` exposed so the Phase 6 leader can normalize worker outputs via tool calls before synthesizing

**Schema:**
```python
STRUCTURED_RESULT_SCHEMA = {
    "status": "done",           # "done" | "partial" | "failed"
    "summary": "...",           # 1-3 sentence summary
    "files_changed": ["..."],   # list of modified paths (empty if none)
    "key_findings": "...",      # ≤500 tokens of discoveries
    "next_steps": "..."         # empty string if nothing
}
```

**Usage:**
```python
# Worker returns result in any format
result = '{"status":"done","summary":"Added JWT","files_changed":["src/auth.js"]}'

# Leader parses and normalizes
from qwenmesh.mesh_bus import parse_structured_result
parsed = parse_structured_result(result)
print(parsed["status"])          # "done"
print(parsed["files_changed"])   # ["src/auth.js"]
print(parsed["_parsed"])         # True (parse succeeded)

# Or via MCP tool (called by leader agent):
# parse_result(result='<worker output>')
```

**Why this matters:**
- Leader can route programmatically based on `status` (retry on `"failed"`, escalate on `"partial"`)
- `files_changed` enables automatic lock release via `release_lock()` (synergy with Decision #8)
- `key_findings` can be posted to Shared Knowledge Blackboard (Decision #12)
- `_parsed` flag helps Leader detect non-compliant workers and retry with clearer instructions
- Eliminates fuzzy string matching like `if "success" in result` or regex extraction

**Tests:** `tests/test_structured_output.py` — 13 tests covering prompt structure, parsing strategies, normalization, and fallback behavior. All passing.

---

#### ✅ File Watchers Implementation (Design Decision #11)

**What was implemented:**
- New module `qwenmesh/watcher.py` with `BusEventWaiter` class
- **Primary path:** `watchdog.Observer` using native OS filesystem notification APIs
  - Windows: `ReadDirectoryChangesW`
  - Linux: `inotify`
  - macOS: `FSEvents`
  - Watches the data directory for changes to `mesh_bus.db` and `mesh_bus.db-wal`
  - Near-zero latency (<10ms), no polling at all
- **Fallback path:** lightweight polling daemon thread (no dependencies)
  - Stats the DB file + WAL file every 250ms
  - Compares `(mtime_ns, size)` tuples to detect changes
  - Still 8x better than the default 2s poll interval
  - Works out-of-the-box without installing `watchdog`
- Integrated into all three agent loops:
  - `QwenWorker.run_forever()` — replaced `await asyncio.sleep(poll_interval)` with `await waiter.wait(timeout=poll_interval)`
  - `PythonAgent.run_forever()` — same pattern
  - `MissionController.run()` — same pattern (1s poll interval for leader)
- `poll_interval` is now a **safety net** (max wait) instead of the primary timing mechanism

**API:**
- `BusEventWaiter(db_path, poll_interval_ms=250)` — constructor
- `await waiter.start()` — start background watcher (watchdog or fallback)
- `await waiter.wait(timeout) -> bool` — block until DB change or timeout; returns `True` if event fired, `False` on timeout
- `await waiter.stop()` — shut down cleanly (idempotent)
- `waiter.using_watchdog` — `True` if primary watchdog path is active

**Usage:**
```python
from qwenmesh.watcher import BusEventWaiter

waiter = BusEventWaiter(bus.db_path)
await waiter.start()
try:
    while True:
        if await run_once() == 0:
            # Wait until DB changes OR timeout elapses
            fired = await waiter.wait(timeout=2.0)
            # fired=True → DB changed (another agent wrote to bus)
            # fired=False → timeout (safety net, no activity)
finally:
    await waiter.stop()
```

**Why this matters:**
- Reduces wake-up latency from 2 seconds to ≤250ms (fallback) or <10ms (watchdog)
- Eliminates unnecessary SQLite connections + queries when no messages arrive
- No mandatory new dependencies — works immediately with fallback path
- Users can `pip install watchdog` for even lower latency without code changes

**Tests:** `tests/test_file_watchers.py` — 10 tests covering timeout behavior, DB change detection, lifecycle, integration with real `MessageBus`, edge cases. All passing.

---

#### ✅ Shared Knowledge Blackboard Implementation (Design Decision #12)

**What was implemented:**
- New `knowledge` table in `mesh_bus.db` (SQLite, consistent with locks table)
- `MessageBus.post_knowledge(key, value, tags="")` → bool — INSERT OR REPLACE (upsert by key)
- `MessageBus.get_knowledge(key)` → dict | None — read one entry
- `MessageBus.list_knowledge(pattern="", tags="", limit=100)` → list[dict] — filter by SQL LIKE on key and/or tag substring; ordered by `updated_at DESC`
- `MessageBus.delete_knowledge(key, force=False)` → bool — **owner-only by default** (source must match `self.agent_id`); `force=True` for leader override
- `MessageBus.knowledge_summary(max_entries=20, max_chars=2000)` → str — formatted for prompt injection; returns `""` if empty
- MCP tools exposed: `post_knowledge`, `read_knowledge`, `list_knowledge`, `delete_knowledge`, `knowledge_summary`
- `meshctl knowledge` CLI command with full CRUD + filtering + summary

**Schema:**
```sql
CREATE TABLE knowledge (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    source TEXT NOT NULL,
    tags TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_knowledge_source ON knowledge (source);
CREATE INDEX idx_knowledge_updated ON knowledge (updated_at);
```

**Usage:**
```powershell
# Post a discovery
& $py -m qwenmesh.meshctl knowledge --post "auth_strategy" --value "JWT (HS256)" --tags "auth,api"

# List all entries
& $py -m qwenmesh.meshctl knowledge

# Filter by key pattern or tag
& $py -m qwenmesh.meshctl knowledge --pattern "%auth%"
& $py -m qwenmesh.meshctl knowledge --tags "auth"

# Get compact summary for prompt injection
& $py -m qwenmesh.meshctl knowledge --summary --limit 10 --max-chars 2000

# Programmatic
bus = MessageBus("LEADER")
bus.post_knowledge("db_schema", "User(id, name, email)", tags="database")
summary = bus.knowledge_summary(max_entries=20)
# Inject `summary` into build_task_prompt() context
```

**Synergies with other decisions:**
- **#8 (File Locks):** When a worker finishes a file-editing task, it can post `files_changed` to the blackboard so the next worker knows "this file was recently modified by A"
- **#9 (Structured Output):** The `key_findings` field in the structured result schema is the natural source for blackboard posts. The leader can parse `key_findings` and auto-post them to the blackboard
- **#10 (Heartbeat):** Leader can inject `knowledge_summary()` into new task contexts to give workers fresh architectural context

**Why this matters:**
- Eliminates redundant file reads across workers (saves tokens + time)
- Keeps all agents aligned on shared architectural context
- Leader can curate the blackboard (force-delete stale/wrong entries)
- Summary format is prompt-injection ready (no extra parsing needed)
- Owner-only delete prevents workers from accidentally removing each other's discoveries

**Tests:** `tests/test_knowledge_blackboard.py` — 21 tests covering API, upsert, owner-only delete, force delete, pattern/tag filtering, summary formatting, and MCP tool callability. All passing.

---

#### ✅ Task Assignment + Result Aggregation Implementation (Phase 6)

**What was implemented:**
- New module `qwenmesh/leader.py` with `MeshLeader` class
- New `tasks` table in `mesh_bus.db` for persistent task tracking
- `MessageBus.record_task()`, `update_task()`, `get_task()`, `list_tasks()`, `worker_load()` methods
- `MeshLeader.assign_task()` — load-balanced assignment (Decision #6)
- `MeshLeader.collect_results()` — parses structured results, releases locks, posts findings
- `MeshLeader.aggregate_mission()` — computes mission summary and updates status
- MCP tools exposed: `assign_task`, `collect_results`, `aggregate_mission`, `list_tasks`, `worker_loads`
- `meshctl` CLI commands: `assign`, `collect`, `aggregate`, `tasks`, `loads`

**Task Assignment (Decision #6: route by load, not capability):**
- `assign_task(prompt, files, mission_id, priority, context, task_id)` → dict
  - Lists online workers with role="worker"
  - Computes load score: `pending+delivered inbox count + (1 if busy else 0)`
  - Picks worker with lowest load (ties broken alphabetically for determinism)
  - Records task in `tasks` table with status="assigned"
  - Sends task envelope with `msg_type="task"`
- **File lock conflict (Decision #8 synergy):**
  - Before assigning, checks if any of `files` is locked by another agent
  - If conflict → records task with status="queued", returns `{"status": "queued", "reason": "file locked: ..."}`
  - `dispatch_queued()` retries queued tasks when locks free up
- **Knowledge injection (Decision #12 synergy):**
  - If `context` not provided, injects `knowledge_summary()` into task context
  - Worker receives fresh architectural discoveries alongside the task

**Batch Assignment:**
- `assign_tasks(specs, mission_id)` — assigns multiple tasks with local load accounting
- Tracks in-flight assignments so subsequent tasks in the batch don't all go to the same worker
- Example: 3 tasks across 2 workers → 2 to one, 1 to the other (not 3 to one)

**Result Collection (Decision #9 synergy):**
- `collect_results(timeout, mission_id)` → list[dict]
  - Receives messages addressed to leader with `msg_type="result"`
  - Parses payload JSON → inner `"result"` field → `parse_structured_result()` (Decision #9)
  - Updates task record: `status` (done/partial/failed), `result` (parsed JSON)
  - **Releases locks on `files_changed`** (Decision #8): calls `break_lock()` for each file
  - **Posts `key_findings` to blackboard** (Decision #12): key=`{task_id}:findings`, tags=`auto,findings,{mission_id}`
  - Acks the message
  - Returns normalized result dicts

**Mission Aggregation:**
- `aggregate_mission(mission_id)` → dict
  - Queries all tasks for the mission from `tasks` table
  - Counts by status: done, partial, failed, queued, assigned
  - Aggregates:
    - `files_changed`: union of all task results (deduplicated)
    - `key_findings`: list of all findings
    - `next_steps`: list of all next steps
  - Determines mission status:
    - All tasks done → `"complete"`
    - Mix of done/failed/partial → `"partial"`
    - All failed → `"failed"`
    - Any still assigned/queued → `"running"`
    - No tasks → `"empty"`
  - Calls `bus.set_mission_status(mission_id, status)` to update missions table
  - Returns summary dict with all fields + full task list

**Schema:**
```sql
CREATE TABLE tasks (
    task_id TEXT PRIMARY KEY,
    mission_id TEXT,
    assigned_to TEXT,
    prompt TEXT NOT NULL,
    files TEXT,           -- JSON list
    context TEXT,         -- JSON object
    status TEXT NOT NULL DEFAULT 'assigned',  -- assigned|queued|done|partial|failed|superseded
    result TEXT,          -- JSON structured result
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_tasks_mission ON tasks (mission_id);
CREATE INDEX idx_tasks_status ON tasks (status);
CREATE INDEX idx_tasks_assigned ON tasks (assigned_to);
```

**Usage:**
```python
from qwenmesh.leader import MeshLeader

leader = MeshLeader("CTRL")

# Assign a single task
res = leader.assign_task(
    prompt="Add JWT validation to auth.js",
    files=["src/auth.js"],
    mission_id="m_20260804_120000"
)
# {"status": "assigned", "task_id": "abc123", "assigned_to": "G", "load": 0}

# Or queued if file locked:
# {"status": "queued", "task_id": "abc123", "reason": "src/auth.js (held by OTHER)"}

# Batch assignment
specs = [
    {"prompt": "Task 1", "files": ["src/a.js"]},
    {"prompt": "Task 2", "files": ["src/b.js"]},
]
results = leader.assign_tasks(specs, mission_id="m_20260804_120000")

# Collect results (blocks up to 30s)
collected = leader.collect_results(timeout=30, mission_id="m_20260804_120000")
# [{"task_id": "abc123", "agent": "G", "status": "done", "parsed": {...}, ...}]

# Aggregate mission
summary = leader.aggregate_mission("m_20260804_120000")
# {
#     "mission_id": "m_20260804_120000",
#     "total": 2,
#     "done": 2, "partial": 0, "failed": 0,
#     "status": "complete",
#     "files_changed": ["src/auth.js", "src/api.js"],
#     "key_findings": ["API uses JWT", "Rate limit is 100/min"],
#     "next_steps": ["Run integration tests"],
#     "tasks": [...]
# }
```

```powershell
# CLI: assign a task
& $py -m qwenmesh.meshctl assign --prompt "Add JWT validation" --files "src/auth.js" --mission "m_20260804"

# CLI: show worker loads
& $py -m qwenmesh.meshctl loads

# CLI: collect results
& $py -m qwenmesh.meshctl collect --timeout 30 --mission "m_20260804"

# CLI: aggregate mission
& $py -m qwenmesh.meshctl aggregate "m_20260804"

# CLI: list tasks
& $py -m qwenmesh.meshctl tasks --mission "m_20260804" --status "done"
```

**Synergies with other decisions:**
- **#6 (Generalist Workers):** Assignment is load-based, not capability-based. Any worker can handle any task.
- **#8 (File Locks):** Checks locks before dispatching (queues if busy); releases locks on `files_changed` after completion
- **#9 (Structured Output):** Parses worker results into normalized format; leader can programmatically route based on `status`
- **#10 (Heartbeat):** Load score includes `current_task` from heartbeat (busy flag)
- **#11 (File Watchers):** `collect_results` can use `BusEventWaiter` for event-driven result collection (not yet integrated)
- **#12 (Knowledge Blackboard):** Injects `knowledge_summary()` into task context; posts `key_findings` to blackboard after each result

**Why this matters:**
- **Deterministic coordination:** All logic is Python-side, no LLM required for assignment/aggregation
- **Load balancing:** Distributes tasks evenly across workers (prevents one worker from getting overloaded)
- **Crash recovery:** Queued tasks auto-retry when locks free up (no manual intervention)
- **Automatic cleanup:** Locks released on completion, findings posted to blackboard (zero manual work)
- **Mission visibility:** Leader can see full mission status at any time (not just "did the last task finish?")
- **Composable:** Can be used by MissionController (YAML missions), Agent C (Qwen leader via MCP), or standalone scripts

**Tests:** `tests/test_leader.py` — 17 tests covering assignment (load balancing, lock conflicts, offline workers, batch), result collection (parsing, lock release, knowledge posting, ack), aggregation (complete/partial/empty), and MCP tool registration. All passing.

---

### Phase 7: Headless Worker Implementation ✅ IMPLEMENTED
**Goal:** Strip GUI from workers (A, B, D, F, G), keep only leader (C) visible.

**Tasks:**
1. ✅ Patch `qwen-src/out/main/index.js` with conditional `.show()` based on `QWEN_HEADLESS` env var
2. ✅ Update `mesh-start.ps1` to pass env vars (leader=no var, workers=`QWEN_HEADLESS=1`)
3. ✅ Add Chromium flags to disable background throttling
4. ✅ Test headless operation:
   - ✅ Workers stay hidden
   - ✅ CDP still works
   - ✅ No stream throttling
   - ✅ MCP tools still callable

**Success Criteria:** 1 GUI leader + 5 headless workers all functional ✅

**Estimated Effort:** 1-2 hours

#### Implementation Details

**1. Electron Patch (`qwen-src/out/main/index.js`)**
Three `.show()` calls patched with `if (!process.env.QWEN_HEADLESS)`:
- `createWindow()` early return (line ~571)
- `ready-to-show` handler (line ~623)
- `activate` handler (line ~691)

The window is still created (BrowserWindow with `show: false`) — CDP connects to the hidden webview normally. Only the `.show()` call is suppressed when `QWEN_HEADLESS=1`.

**2. Anti-Throttling Chromium Flags**
Added as `HEADLESS_CHROMIUM_FLAGS` in `qwenmesh/qwen_agent.py`:
```
--disable-background-timer-throttling
--disable-backgrounding-occluded-windows
--disable-renderer-backgrounding
--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling
--disable-features=HardwareMediaKeyHandling
--no-first-run
--no-default-browser-check
```

These prevent Windows from throttling the hidden Electron renderer, ensuring:
- CDP stays responsive (<10ms round-trip)
- Streaming continues without pause
- MCP tool calls fire instantly
- No occlusion-based CPU throttling

**3. `launch_qwen()` API**
```python
def launch_qwen(spec, extra_args=None, headless=False) -> Popen:
```
- `headless=True` → adds all anti-throttling flags + sets `QWEN_HEADLESS=1` env var
- `headless=False` (default) → normal GUI launch

**4. CLI**
```powershell
# Launch a single agent as headless
python -m qwenmesh.qwen_agent launch --agent-id G --headless --wait

# Start worker bridge with auto-launch in headless mode
python -m qwenmesh.qwen_agent worker --agent-id G --headless
```

**5. `mesh-start.ps1`**
```powershell
.\scripts\mesh-start.ps1                     # All agents (C=GUI, rest=headless)
.\scripts\mesh-start.ps1 -Workers C,G        # Just C and G
.\scripts\mesh-start.ps1 -GuiAgents C        # Override which get GUI
```

**Tests:** `tests/test_headless.py` — 16 tests covering:
- Chromium flag set completeness
- `launch_qwen()` headless vs normal launch (args, env vars, extra_args)
- `QwenWorker` headless attribute storage
- Missing exe error handling

---

### Phase 8: Production Hardening ✅ COMPLETE
**Goal:** Make the mesh robust for long-running operation.

**Tasks:**
1. **Worker self-healing:**
   - ✅ **Auto-restart on crash** (see implementation below)
   - ✅ **Re-register bridge if LOCAL_MCP_SERVER wipes** (see implementation below)
   - ✅ **Detect stuck generations + nudge** (see implementation below)
2. **Monitoring dashboard:**
   - ✅ **CDP-based log aggregator** (see implementation below)
   - ✅ **Worker status panel** (terminal dashboard, see implementation below)
   - ✅ **Task queue depth visualization** (see implementation below)
3. **Error handling:**
   - ✅ **Graceful degradation when agent drops** (see implementation below)
   - ✅ **Dead letter queue for failed tasks** (see implementation below)
   - ✅ **Task retry logic (feedback-loop with hints)** (see implementation below)
4. **Performance optimization:**
   - ✅ **Batch task dispatch** (see implementation below)
   - ✅ **Smart task routing (assign to least-busy worker)** (see implementation below)

**Success Criteria:** Mesh runs 24/7 with minimal human intervention

**Estimated Effort:** 4-6 hours

#### Implementation Details: Worker Self-Healing (✅ DONE)

**What it does:** QwenWorker now performs periodic health checks to detect and recover from common failure modes without manual intervention.

**Self-Healing Features:**

1. **Bridge Health Monitoring:**
   - Worker checks bridge registration every 5 minutes (`bridge_check_interval`)
   - If bridge becomes unhealthy (CDP errors, config wiped), attempts automatic re-registration
   - Logs recovery events for monitoring
   - State tracked via `self.bridge_ok` boolean and `self.last_bridge_check` timestamp

2. **Stuck Task Detection:**
   - Tracks when current task was injected via `self.task_injected_at`
   - If no result received after 10 minutes (`stuck_timeout`), sends nudge click
   - Nudge triggers Qwen's input area to wake it from stuck state
   - Resets timer after nudge to avoid repeated attempts

3. **Process Crash Detection:**
   - Monitors Qwen process health every 30 seconds (`process_check_interval`)
   - Detects crashes via `.poll()` (if worker launched Qwen) or CDP connectivity (external process)
   - Triggers automatic relaunch via `_relaunch_qwen()` with bridge re-registration
   - Releases held file locks to prevent deadlocks

**State Variables:**
```python
class QwenWorker:
    def __init__(self, ...):
        # Phase 8: self-healing state
        self.task_injected_at: float | None = None  # when current task was injected
        self.last_bridge_check: float = 0.0  # last time we verified bridge health
        self.bridge_check_interval: float = 300.0  # check bridge every 5 minutes
        self.stuck_timeout: float = 600.0  # nudge Qwen after 10 minutes
        self.qwen_process: subprocess.Popen | None = None  # launched process
        self.process_check_interval: float = 30.0  # check every 30s
        self.last_process_check: float = 0.0
```

**Self-Healing Method:**
```python
async def _self_heal_check(self) -> None:
    """Periodic health checks:
    1. Verify bridge registration (re-register if wiped)
    2. Detect stuck tasks (nudge if no response after timeout)
    3. Detect Qwen process crash (relaunch if needed)
    4. Detect CDP unreachable (relaunch external process)
    """
```

**Integration:**
- `_self_heal_check()` runs during idle time in `run_forever()` loop
- Non-blocking: only runs when no messages are pending
- Safe: catches all exceptions and logs warnings instead of crashing

**Tests:** `tests/test_dead_letter.py` — 7 tests in TestSelfHealing covering:
- Self-healing state variable initialization (all 7 variables)
- `_self_heal_check` method existence
- `_relaunch_qwen` method existence
- Auto-restart state variable defaults
- CLI args `--max-restarts` and `--restart-backoff` parsing

**Why this matters:**
- Reduces manual intervention for common failures
- Automatically recovers from bridge config wipes (common in long-running sessions)
- Prevents tasks from hanging indefinitely when Qwen gets stuck
- Detects and recovers from process crashes
- Improves 24/7 operation reliability

#### Implementation Details: Auto-Restart on Crash (✅ DONE)

**What it does:** When the Python worker process or the underlying Qwen Electron process crashes, the mesh automatically recovers without human intervention. Two complementary mechanisms handle this:

**1. Process-Level Auto-Restart (cmd_worker):**

The `cmd_worker()` CLI entry point now wraps the entire event loop in a crash-recovery loop with exponential backoff:

```python
def cmd_worker(args):
    max_restarts = args.max_restarts  # 0 = unlimited
    restart_backoff = args.restart_backoff  # initial 5s
    
    while True:
        try:
            asyncio.run(run())
            break  # normal exit
        except KeyboardInterrupt:
            break  # user stop
        except Exception as exc:
            # crash detected — log, wait, restart
            time.sleep(current_backoff)
            current_backoff = min(current_backoff * 2, 60)  # cap at 60s
            worker = QwenWorker(...)  # fresh instance
```

**Features:**
- **Exponential backoff**: 5s → 10s → 20s → 40s → 60s (cap), prevents restart storms
- **Smart backoff reset**: If worker ran >5 minutes before crash, backoff resets to initial value
- **Configurable max restarts**: `--max-restarts N` (0=unlimited default)
- **Tracks launch**: Sets `worker.qwen_process` when `--auto-launch` is used so crash detection works
- **Clean state**: Creates a fresh `QwenWorker` instance on each restart

**CLI Usage:**
```powershell
# Default: unlimited restarts, 5s initial backoff
python -m qwenmesh.qwen_agent worker --agent-id G --headless

# Limited restarts, longer backoff
python -m qwenmesh.qwen_agent worker --agent-id G --headless \
    --max-restarts 10 --restart-backoff 10.0
```

**2. In-Process Crash Detection (_self_heal_check):**

The `_self_heal_check()` method (called every idle cycle) detects Qwen process crashes in two scenarios:

- **Check 3**: If the worker launched Qwen (`qwen_process is not None`), it calls `.poll()` every 30s. If the process exited (non-None return code), triggers `_relaunch_qwen()`.
- **Check 4**: If the worker didn't launch Qwen (external process), it tries CDP connectivity every 30s. If CDP is unreachable, triggers relaunch.

**_relaunch_qwen() method:**
- Launches fresh Qwen process with correct headless/GUI mode
- Waits for CDP readiness (90s timeout)
- Re-registers bridge automatically
- Releases any held file locks (prevents deadlock)
- Clears stale task state

**State Variables:**
```python
class QwenWorker:
    def __init__(self, ...):
        self.qwen_process: subprocess.Popen | None = None
        self.process_check_interval: float = 30.0  # check every 30s
        self.last_process_check: float = 0.0
```

**Tests:** `tests/test_dead_letter.py` — 7 tests in TestSelfHealing covering:
- Auto-restart state variable initialization (`qwen_process`, `process_check_interval`)
- `_relaunch_qwen` method existence
- CLI args `--max-restarts` and `--restart-backoff` parsing

**Why this matters:**
- Mesh survives Qwen crashes, OOM kills, and unexpected exits
- No need to babysit workers running 24/7
- Exponential backoff prevents thundering herd on persistent failures
- Combined with bridge recovery + stuck task detection, provides complete resilience

#### Implementation Details: Dead Letter Queue (✅ DONE)

**What it does:** Messages that fail `MAX_NACK_FAILURES` times (default: 3) are moved to a `dead_letter` table instead of being re-queued indefinitely. This prevents infinite retry loops for permanently broken messages.

**Database Changes:**
- New `dead_letter` table: `msg_id`, `from_agent`, `to_agent`, `msg_type`, `priority`, `mission_id`, `payload`, `failures`, `reason`, `created_at`, `failed_at`
- Added `failures` column to `messages` table (migration-safe)
- `MAX_NACK_FAILURES = 3` constant

**API Changes:**
```python
# MessageBus methods
bus.nack(msg_id, reason="")  # Now tracks failure count, dead-letters after 3
bus.list_dead_letters(limit=100)  # Returns dead-letter entries
bus.revive_dead_letter(msg_id)  # Moves back to pending with failures=0
bus.clear_dead_letters(older_than_s=86400)  # Cleanup old entries
bus.dead_letter_count()  # Returns total dead messages

# sweep_stale() now also dead-letters stuck delivered messages
```

**MCP Tools (3):**
```python
dead_letter_list(limit=50)  # List dead messages
dead_letter_revive(msg_id)  # Retry a dead message
dead_letter_clear(older_than_hours=24)  # Cleanup old entries
```

**CLI Commands:**
```powershell
# List dead-letter queue
meshctl dead-letter

# Revive specific messages
meshctl dead-letter --revive abc123 def456

# Clear old entries (default: >24h old)
meshctl dead-letter --clear
meshctl dead-letter --clear --older-than-hours 0  # Clear all
```

**Why this matters:**
- Prevents infinite retry loops for malformed payloads or permanent failures
- Makes debugging easier (you can inspect why a message kept failing)
- Self-healing: revive messages after fixing the underlying issue
- Monitor health: high dead-letter count = systemic problem

**Tests:** `tests/test_dead_letter.py` — 14 tests covering:
- Failure count tracking (nack increments)
- Dead-letter migration after MAX_NACK_FAILURES
- Payload preservation (all fields copied)
- Reason recording (last nack reason stored)
- Revive operation (resets failures to 0)
- Clear operation (with age filtering)
- sweep_stale() integration (stuck messages also dead-lettered)
- MCP tool registration
- Self-healing state (QwenWorker.bridge_ok)

#### Implementation Details: Graceful Degradation When Agent Drops (✅ DONE)

**What it does:** When an agent goes offline (heartbeat stale for >90s), its pending tasks are automatically reassigned to available online agents. This prevents tasks from being stuck indefinitely when a worker crashes or loses connectivity.

**How it works:**

1. **Detection:** `sweep_stale()` (called by `MeshMonitor` every 15s) detects agents with stale heartbeats (>90s) and marks them offline.

2. **Reassignment:** When an agent is marked offline, all its pending messages are reset to `status='pending'` so other agents can pick them up.

3. **Logging:** The monitor logs which tasks were reassigned, including task_id and mission_id for debugging.

**Database Changes:**
- No schema changes required (uses existing `messages` and `agents` tables)
- `sweep_stale()` now updates message status when agents go offline

**API Changes:**
```python
# MessageBus methods
bus.reassign_offline_agent_tasks()  # Returns list of reassigned tasks
bus.get_pending_tasks_for_agent(agent_id)  # Query pending tasks for an agent
bus.list_online_agents(kind=None)  # List online agents, optionally filtered by kind

# sweep_stale() now also reassigns pending tasks from offline agents
```

**Monitor Integration:**
```python
class MeshMonitor:
    def sweep_once(self) -> dict:
        summary = self.bus.sweep_stale(...)
        
        # Phase 8: Graceful degradation
        reassigned = self.bus.reassign_offline_agent_tasks()
        summary["reassigned_tasks"] = reassigned
        
        if reassigned:
            log.info("reassigned %d task%s from offline agents", ...)
            for task in reassigned:
                log.info("  task %s (mission %s) was assigned to %s", ...)
```

**Example Scenario:**
1. Mission controller sends task `t1` to agent `B`
2. Agent `B` crashes (no heartbeat for 90s)
3. Monitor's next sweep detects `B` is offline
4. Task `t1` is reset to `status='pending'`
5. Another online agent (e.g., `C`) picks up `t1` on its next `receive()` call
6. Mission completes successfully despite `B`'s failure

**Tests:** `tests/test_dead_letter.py` — 6 tests in TestGracefulDegradation covering:
- `sweep_stale()` marks agents offline after stale heartbeat
- Pending tasks are reassigned when agent goes offline
- `reassign_offline_agent_tasks()` returns correct task list
- `get_pending_tasks_for_agent()` queries pending messages
- `list_online_agents()` filters by status and kind
- Monitor logs reassigned tasks correctly

**Why this matters:**
- Tasks don't get stuck when workers crash
- System continues operating with reduced capacity instead of failing completely
- No manual intervention needed to reassign tasks
- Works with existing mission controller logic (tasks remain in pending queue)
- Complements dead-letter queue: transient failures are retried, permanent failures are dead-lettered

**Synergy with other Phase 8 features:**
- **Dead Letter Queue**: Tasks that fail 3× are moved to dead_letter (permanent failures)
- **Graceful Degradation**: Tasks from offline agents are reassigned (transient failures)
- **Self-Healing**: Workers auto-recover from crashes and re-register
- **Together**: Complete resilience for 24/7 operation

#### Implementation Details: CDP-Based Log Aggregator (✅ DONE)

**What it does:** Collects JavaScript console logs, uncaught exceptions, and browser-level logs from all 6 running Qwen Electron agents into a single, unified log stream. This eliminates the need to open 6 separate DevTools panels when debugging a multi-agent mission.

**How it works:**

1. **CDP Event Subscription:** Extended `CdpClient` in `qwen_agent.py` with an `on_event(callback)` method. The `_reader()` loop now distinguishes between command responses (have `id`) and CDP events (no `id`), dispatching events to registered handlers.

2. **LogAggregator Class** (`qwenmesh/log_aggregator.py`):
   - Connects to each agent's CDP WebSocket via `find_chat_target()`
   - Enables `Runtime.enable` and `Log.enable` CDP domains
   - Routes CDP events to Python's `logging` framework:
     - `Runtime.consoleAPICalled` → `console.log/warn/error` → mapped to `INFO/WARNING/ERROR`
     - `Runtime.exceptionThrown` → uncaught JS exceptions → `ERROR`
     - `Log.entryAdded` → browser-level logs (network, security) → `INFO/WARNING/ERROR`
   - Writes to a rotating log file (`data/logs/mesh_agents.log`, 5MB × 3 backups) with agent ID tags

3. **CLI Integration:**
   ```bash
   # Stream logs from all agents in real-time
   python -m qwenmesh.log_aggregator
   
   # Stream only from agents A and G
   python -m qwenmesh.log_aggregator --agents A,G
   
   # Via meshctl: tail the last 50 lines
   python -m qwenmesh.meshctl logs --tail
   
   # Clear the log file
   python -m qwenmesh.meshctl logs --clear
   ```

**Log Format:**
```
[2026-08-06 03:15:42] [INFO] [G] MCP tool call: send_message to CTRL
[2026-08-06 03:15:43] [ERROR] [A] EXCEPTION: Uncaught TypeError: Cannot read property 'x'
[2026-08-06 03:15:44] [WARNING] [B] [network] Failed to load resource: 404
```

**API Changes:**
```python
# CdpClient (qwenmesh/qwen_agent.py)
class CdpClient:
    def on_event(self, callback):
        """Register a callback for CDP events."""
        self._event_handlers.append(callback)

# LogAggregator (qwenmesh/log_aggregator.py)
class LogAggregator:
    async def attach_agent(self, spec: QwenAgentSpec) -> bool
    async def detach_agent(self, agent_id: str)
    async def run_all_agents(self, poll_interval=30.0)
    async def run_specific_agents(self, agent_ids, poll_interval=30.0)
```

**Tests:** `tests/test_log_aggregator.py` — 19 tests covering:
- `LogAggregator` initialization (file + stdout handlers, rotating config)
- Console log routing (log, warning, error, mixed args)
- Exception handling (uncaught JS errors)
- Browser log entry processing
- CDP event dispatch routing
- `CdpClient` event handler registration and dispatch (verifies the `_reader()` loop correctly separates responses from events)
- `meshctl logs` CLI argument parsing

**Why this matters:**
- Single pane of glass for debugging all 6 Qwen agents
- Rotating logs prevent disk fill-up during long-running missions
- Agent ID tagging makes it easy to grep/filter by agent
- Real-time streaming enables live monitoring during mission execution
- Historical logs help diagnose issues after the fact

#### Implementation Details: Worker Status Panel (✅ DONE)

**What it does:** A terminal-based monitoring dashboard that displays real-time status of all agents, queue depths, task progress, and recent activity. Refreshes automatically and supports ANSI color coding.

**Module:** `qwenmesh/status_panel.py`

**Dashboard Sections:**

1. **Agent Status** — Lists every registered agent with:
   - Name, role (worker/leader), kind (python/qwen)
   - Online/offline status with ANSI color coding (green/red)
   - Last-seen timestamp (relative age: "2m ago", "1h ago")
   - Current task ID (if busy)
   - Queue depth (pending + delivered inbox count)
   - ASCII load bar (`[#####     ]`)

2. **Task Queue** — Shows:
   - Count of pending and assigned tasks
   - Table of up to 10 pending tasks with: task_id, mission_id, assigned_to, priority

3. **Recent Activity** — Last 5 messages across the bus:
   - Timestamp, sender → receiver, message type, status, msg_id

4. **Active Missions** — Up to 3 running missions:
   - Mission ID, goal (truncated), status, progress (done/total tasks), last updated

**CLI Usage:**
```bash
# Standalone
python -m qwenmesh.status_panel                     # Refresh every 5s (default)
python -m qwenmesh.status_panel --refresh 10        # Refresh every 10s
python -m qwenmesh.status_panel --once              # Print once and exit
python -m qwenmesh.status_panel --no-color          # Disable ANSI colors

# Via meshctl
python -m qwenmesh.meshctl dashboard
python -m qwenmesh.meshctl dashboard --refresh 5
python -m qwenmesh.meshctl dashboard --once
```

**Key Functions:**
```python
def render_dashboard(bus: MessageBus, use_color: bool = True) -> str:
    """Render the complete dashboard as a string."""

def cmd_dashboard(args: argparse.Namespace) -> int:
    """CLI entry point — runs continuous refresh loop or prints once."""

# Helper utilities
def _format_age(dt: datetime | None) -> str:     # "2m ago", "1h ago", "never"
def _load_bar(value, max_value=10, width=10) -> str:  # ASCII load bar
def _status_color(status: str) -> str:           # ANSI color codes
```

**Resource Safety:**
- Uses `closing()` wrappers around `bus._connect()` calls to prevent connection leaks during continuous refresh loops
- Cross-platform screen clear (`os.system('cls')` on Windows, `clear` on Unix)
- Graceful `KeyboardInterrupt` handling on stop

**Tests:** `tests/test_status_panel.py` — 24 tests covering:
- Helper functions: timestamp parsing, age formatting, load bar rendering
- Dashboard rendering: empty state, with agents, with tasks, with messages, with missions
- ANSI color enable/disable
- CLI argument parsing and `--once` mode
- Integration: live bus updates reflected in dashboard, agent online/offline status

**Why this matters:**
- No need for separate DevTools panels to monitor agent health
- Works over SSH or any terminal — no browser required
- Color coding gives instant visual feedback (green = healthy, red = offline)
- Load bars make it obvious which workers are overloaded
- Task queue visibility prevents silent task starvation

#### Implementation Details: Queue Depth Visualization (✅ DONE)

**What it does:** Enhanced the status panel dashboard with a per-agent queue depth breakdown section showing pending/delivered/acked message counts with ASCII bar charts.

**Module:** `qwenmesh/status_panel.py` (addition to existing `render_dashboard()`)

**New Dashboard Section: "QUEUE DEPTH PER AGENT"**

```
QUEUE DEPTH PER AGENT
--------------------------------------------------------------------------------
  Agent    Pending    Delivered  Acked      Total    Visual
  --------------------------------------------------------------------------------
  A        2          1          15         3        [###       ]
  B        0          0          8          0        [          ]
  PW1      1          0          25         1        [#         ]
```

**How it works:**
- Queries the `messages` table grouped by `to_agent` and `status`
- Shows pending (waiting to be picked up), delivered (being processed), and acked (completed) counts
- ASCII load bar visualizes total active queue depth (pending + delivered)
- Helps identify bottleneck agents and detect stuck tasks (high delivered, low acked)

**Synergy with other features:**
- Works with **Smart Routing**: visual confirmation of load-balanced dispatch
- Works with **Graceful Degradation**: shows when tasks are reassigned after agent drops

**Tests:** `tests/test_smart_routing.py::TestQueueDepthVisualization` — 2 tests covering:
- Dashboard shows queue depth section with agent names
- Dashboard shows pending/delivered/acked breakdown

---

#### Implementation Details: Smart Task Routing (✅ DONE)

**What it does:** Added multiple routing strategies for worker selection, replacing the hard-coded "least-busy" approach with configurable strategies.

**Module:** `qwenmesh/leader.py` (`MeshLeader`)

**Strategies:**

| Strategy | Behavior | Use Case |
|----------|----------|----------|
| `least_busy` | Pick worker with lowest load (default) | General-purpose, balanced load |
| `round_robin` | Cycle through workers in alphabetical order | Fair distribution, predictable assignment |
| `random` | Pick a random online worker | Avoiding hotspots, testing |

**API:**
```python
# Public method
worker = leader.pick_worker(strategy="least_busy", kind="python")

# Internal method (used by assign_task, dispatch_batch)
worker = leader._pick_worker(candidates, local_load={}, strategy="round_robin")
```

**MCP Tool:** `pick_worker`
```json
// Input
{"strategy": "least_busy", "kind": "python"}
// Output
{"worker": "PW2", "strategy": "least_busy"}
```

**Key Features:**
- `kind` filter: restrict selection to "python" or "qwen" agents
- `local_load` tracking: batch assignments don't dump everything on the same worker
- Deterministic tie-breaking: alphabetical sort on load ties
- Round-robin state: `_rr_index` persists across calls within a leader instance

**Tests:** `tests/test_smart_routing.py::TestSmartRouting` — 5 tests covering:
- Least-busy picks lowest load worker (alphabetical tiebreak)
- Round-robin cycles through all workers evenly
- Random picks valid workers
- Kind filter restricts to python/qwen agents
- Returns None when no workers available

---

#### Implementation Details: Task Retry Logic with Feedback Loop (✅ DONE)

**What it does:** When a task fails or produces partial results, the leader can retry it with an optional feedback hint. The hint is appended to the original prompt so the worker knows what to fix. Attempt count is tracked to prevent infinite retries.

**Module:** `qwenmesh/leader.py` (`MeshLeader.retry_task()`)

**How it works:**
1. Leader detects a failed/partial task (via `collect_results()` or manual inspection)
2. Calls `retry_task(task_id, hint="what went wrong")`
3. System appends a `--- FEEDBACK FROM PREVIOUS ATTEMPT ---` block to the prompt
4. Task is re-dispatched to a (possibly different) worker
5. Attempt counter stored in task context (`_retry_attempt`)
6. Stops after `max_attempts` (default 3)

**Prompt Enhancement:**
```
Original prompt...

--- FEEDBACK FROM PREVIOUS ATTEMPT (#1) ---
The previous attempt failed or was incomplete.
HINT: API returned 401 - please check authentication headers
Please address this and try again.
--- END FEEDBACK ---
```

**API:**
```python
result = leader.retry_task(
    task_id="t_abc123",
    hint="API returned 401 - check auth headers",
    max_attempts=3,
    strategy="least_busy"
)
# {"status": "retried", "task_id": "t_abc123", "assigned_to": "PW2", "attempt": 2, "hint": "..."}
```

**Return Values:**
| Status | Meaning |
|--------|---------|
| `retried` | Task was re-dispatched with hint |
| `no_task` | Task ID not found |
| `max_retries` | Exceeded max_attempts |
| `no_workers` | No online workers available |

**MCP Tool:** `retry_task`
```json
// Input
{"task_id": "t_abc123", "hint": "Tests failing on line 42", "max_attempts": 3}
// Output
{"status": "retried", "task_id": "t_abc123", "assigned_to": "PW1", "attempt": 2, "hint": "..."}
```

**Synergy with other features:**
- Works with **Dead Letter Queue**: permanently failed tasks can be revived then retried with hints
- Works with **Structured Output**: leader parses result status to decide if retry is needed
- Works with **Smart Routing**: retries can go to a different worker if original is overloaded

**Tests:** `tests/test_smart_routing.py::TestTaskRetry` — 5 tests covering:
- Basic retry appends feedback block to prompt
- Attempt counter increments on each retry
- Max attempts limit enforced
- Non-existent task returns `no_task`
- No workers returns `no_workers`

---

#### Implementation Details: Batch Task Dispatch (✅ DONE)

**What it does:** Dispatch multiple tasks at once with smart routing, file lock awareness, and load tracking. Returns a detailed summary of what was dispatched, queued, or skipped.

**Module:** `qwenmesh/leader.py` (`MeshLeader.dispatch_batch()`)

**How it works:**
1. Accepts a list of task specs (prompt, files, priority, context, task_id)
2. For each task:
   - Checks file locks → queues if locked by another agent
   - Picks a worker using the specified strategy
   - Injects knowledge summary into context if not present
   - Records task in DB and sends message
   - Tracks local load to distribute evenly within the batch
3. Returns summary with dispatched/queued/skipped counts and load changes

**API:**
```python
result = leader.dispatch_batch(
    tasks=[
        {"prompt": "Build feature X", "files": ["src/x.js"]},
        {"prompt": "Write tests", "priority": 5},
        {"prompt": "Update docs", "files": ["docs/README.md"]},
    ],
    mission_id="m_20260806_120000",
    strategy="least_busy"
)
```

**Return Value:**
```json
{
    "dispatched": [
        {"task_id": "abc123", "assigned_to": "PW1", "load": 1},
        {"task_id": "def456", "assigned_to": "PW2", "load": 1},
        {"task_id": "ghi789", "assigned_to": "PW3", "load": 1}
    ],
    "queued": [],
    "skipped": [],
    "total_dispatched": 3,
    "total_queued": 0,
    "total_skipped": 0,
    "total_load_before": 0,
    "total_load_after": 3,
    "strategy": "least_busy"
}
```

**MCP Tool:** `dispatch_batch`
```json
// Input
{
    "tasks_json": "[{\"prompt\": \"Build feature X\"}, {\"prompt\": \"Write tests\"}]",
    "mission_id": "m_20260806_120000",
    "strategy": "least_busy"
}
// Output: summary as shown above
```

**Key Features:**
- **File lock awareness**: Tasks with locked files are queued (not failed), dispatched later when locks free
- **Load tracking**: `local_load` dict ensures batch doesn't dump everything on one worker
- **Strategy support**: Uses same routing strategies as `pick_worker()`
- **Knowledge injection**: Automatically adds knowledge summary to task context
- **Auto task IDs**: Generates UUIDs for tasks without explicit IDs

**Synergy with other features:**
- Works with **Smart Routing**: uses `pick_worker()` strategies
- Works with **File Locking (Decision #8)**: respects locks, queues instead of failing
- Works with **Knowledge Blackboard (Decision #12)**: injects shared context
- Works with **Queue Depth Viz**: shows the dispatched tasks in the dashboard

**Tests:** `tests/test_smart_routing.py::TestBatchDispatch` — 6 tests covering:
- Basic batch dispatch assigns all tasks
- Round-robin distributes evenly
- Least-busy respects existing load
- No workers → all tasks skipped
- Load before/after tracking
- File locks → tasks queued instead of dispatched

---

### Phase 9: Token Pool & Rate Limit Management (Deferred)
**Goal:** 10-account pool with automatic rotation when rate limits hit.

**Context:** Each Qwen account has daily rate limits that reset at 5:30 AM IST. When limits hit, the worker stops generating until reset.

**Tasks:**
1. Create 10 Qwen accounts manually
2. Build `pool.json` structure:
   ```json
   [
     {"acct": "A1", "token": "eyJ...", "limitHit": false, "user_id": "..."},
     {"acct": "A2", "token": "eyJ...", "limitHit": false, "user_id": "..."},
     ...
   ]
   ```
3. Implement rotation protocol:
   - Detect rate limit (HTTP 429, DOM message "Daily limit reached", timeout heuristic)
   - Mark current token as `limitHit: true`
   - Pick next fresh token from pool (limitHit: false)
   - Write new token to Cookies DB (`Network/Cookies`)
   - Reload webview (chat.qwen.ai re-reads cookie)
   - Worker resumes with fresh quota
4. Daily reset scheduler:
   - 5:30 AM IST cron job
   - Reset all `limitHit` flags to false
5. Integrate with mesh:
   - Leader tracks global pool state
   - Workers request fresh tokens when needed
   - Smart token assignment (round-robin or least-recently-used)

**Success Criteria:** Mesh runs continuously, auto-rotating through accounts as limits hit

**Estimated Effort:** 6-8 hours

**When to do this:** After Phases 6-8 are stable (explicitly deferred by user)

**Why deferred:**
- Mesh not proven yet — no point scaling something that doesn't work
- Architecture might shift — token rotation depends on final worker design
- Unknown quota patterns — we don't yet know how fast 1 worker burns through daily quota
- DOM extraction just landed — should stabilize E2E first
- Time-sensitive work — mesh foundation is prerequisite for everything else

---

## 🎯 Design Decisions (Validated)

### 1. Priority Order: Phase 6 → 7 → 8 → 9
**Decision:** Multi-agent → Headless → Hardening → Token Pool

**Rationale:**
- **Phase 6 first** (multi-agent) — proves the mesh actually works before optimizing
- **Phase 7 next** (headless) — quick win (~1 hour, 1-line patch), immediately frees GPU/CPU for the harder phases
- **Phase 8** (hardening) — now stabilize with headless already running
- **Phase 9** (tokens) — deferred as agreed, only after foundation is rock-solid

**Why not Phase 6 → 8 → 7 → 9:**
Hardening is the longest phase (4-6h). Doing it before headless means you'd debug GUI resource issues that disappear once headless is on. Better to strip GUIs first, *then* stabilize the leaner system.

---

### 2. Fixed Leader (Agent C) vs Dynamic Leader
**Decision:** Fixed leader (Agent C)

**Rationale:**
- Simplest architecture (matches Kubernetes control plane + workers)
- Easier to debug (one place to watch)
- Proven pattern (CI/CD coordinators, human managers)
- Agent C has GUI visible for human intervention

**Alternatives considered:**
- Dynamic leader (any agent can coordinate) — more complex, no clear benefit
- Peer-to-peer (all agents equal) — harder to debug, no single source of truth

**Role assignments:**
| Role | Agent | Responsibility |
|---|---|---|
| **Leader** | C | Dispatches tasks, aggregates results, failure handling, human interface |
| **Workers** | A, B, D, F, G | Execute tasks, report status, request clarification |

---

### 3. Task Types: Open/Flexible (No Hardcoding)
**Decision:** Task-type agnostic envelope

**Rationale:**
- Leader and workers figure out semantics via natural language
- No rigid categories like "code" vs "research"
- LLM's job to interpret task type

**Task envelope structure:**
```json
{
  "task_id": "uuid",
  "from": "leader_C",
  "to": "worker_A",
  "instruction": "free-form text from leader",
  "context": {"any": "JSON leader wants to pass"},
  "deadline": "timestamp (optional)",
  "priority": 1-10
}
```

**Why no hardcoding:**
- Mesh stays flexible for any task type
- No need to update mesh code when adding new task types
- Leader can dispatch "research", "code", "file ops" all through same envelope
- Workers use MCP tools (desktop_commander) to execute whatever the task requires

---

### 4. Failure Handling: Feedback-Loop Retry
**Decision:** Retry same worker with improvement hints (up to N times)

**Rationale:**
- Matches how good managers operate
- Avoids wasted rework on different workers when issue is task clarity
- Leader analyzes failure and provides specific hints

**Protocol:**
```
Worker fails task
    ↓
Leader analyzes failure
    ↓
Leader re-dispatches SAME worker with:
  • Original task
  • Failure reason
  • Specific improvement hints
    ↓
Retry up to N times (configurable, e.g., N=3)
    ↓
If still fails after N attempts:
  → Mark as FAILED, log for human review
  → Leader can choose to try different worker
  → Or escalate (alert in leader GUI)
```

**Why same worker:**
- If failure is due to unclear task, retrying on different worker wastes time
- Same worker has context from previous attempt
- Leader can provide increasingly specific hints

**When to try different worker:**
- Worker crashes repeatedly (infrastructure issue)
- Worker's account hits rate limit (token issue)
- After N failures on same worker, leader can escalate to different worker

---

### 5. Monitoring Visibility: Chat Narration + Terminal Status
**Decision:** Leader shows status in chat + terminal snapshot command

**Primary: Option C — Leader shows status in chat**
- Natural interface (you're already watching leader C)
- Zero new infrastructure
- Leader narrates: *"Dispatching task X to worker G"*, *"Worker B completed research task — results in `/data/results.json`"*, *"Worker A failed twice on code task, retrying with hints"*

**Secondary: Terminal command for deep inspection**
- `.\scripts\mesh-status.ps1` — shows bus queue depth, worker heartbeats, recent task history
- Run it whenever you want to peek under the hood
- Not a live dashboard, just a point-in-time snapshot

**Why not full layered visibility:**
- Web UI (Option B) is overkill until the mesh is proven
- Terminal dashboard (Option A) is complex to build well
- Start lean (C + snapshot command), add more visibility only if needed

---

### 6. Generalist Workers: Orchestra Model (No Specialization)
**Decision:** All workers are identical generalists sharing one generic prompt template — no per-task specialization, no role-based routing.

**This is a binding architectural constraint, not an oversight.**

**Rationale:**
- Orchestra model: one leader dispatches to interchangeable workers (like Kubernetes pods)
- Any worker can handle any task type (research, code, file ops, web scraping)
- Routing is by **load** (least-busy worker), not by **capability**
- Workers use MCP tools (desktop_commander) to execute whatever the task requires
- One prompt template = one failure mode to debug, not N

**What this means:**
- The `agents.csv` registry has only two roles: `Leader` (C) and `Worker` (A, B, D, F, G)
- All workers run the identical `QwenWorker` class with the identical prompt wrapper
- There is no "file-reading agent", "research agent", "code agent", or capability-based routing
- Task-type agnostic envelope (Decision #3) is only possible because workers are generalists

**Why NOT specialized agents:**
- Specialization adds routing complexity (which agent handles "research + code" hybrid tasks?)
- Qwen models are already capable across all domains — no need for domain-specific personas
- Harder to rebalance load (if the "code agent" is busy, tasks queue even if 4 other agents are idle)
- More prompt templates = more failure modes = harder to maintain

**Implication for future AIs reading this:**
If you're tempted to propose specialized workers (a "research agent", a "code agent", a "file ops agent"), **stop**. This has been explicitly considered and rejected. The orchestra model (identical interchangeable workers) is the right architecture for this system. If you think specialization is needed, first prove why the generalist model fails — don't add complexity by default.

---

### 7. Worker Prompt Wrapper (`build_task_prompt`)

**Qwen Desktop has no settable system prompt.** Each task is injected as a chat message via CDP, so the worker's effective "system prompt" = the `build_task_prompt()` wrapper + accumulated chat history.

**Actual wrapper** (from `qwenmesh/qwen_agent.py` line ~763):
```
[MESH TASK {task_id} | mission: {mission_id}]

{leader's free-form prompt}

=== MANDATORY REPORTING STEP ===
When finished, call the MCP tool "send_message" on the server
"MESH BUS" with exactly these arguments:
  to_agent: "{report_to}"
  msg_type: "result"
  mission_id: "{mission_id}"
  payload: {"task_id": "...", "status": "done", "agent": "...", "mission_id": "...", "result": "<your full result here>"}
Replace <your full result here> with your actual result text.
This MCP call is the ONLY way your result reaches the mesh. You MUST
call send_message as your final action - a text answer alone is NOT
delivered, no matter how complete it is.
```

**Why this matters:**
- The "MANDATORY REPORTING STEP" is non-negotiable — Known Issue #8 proved the model skips `send_message` if instructions aren't forceful enough
- Phase 6 Task 2 must NOT remove this block — only remove leftover Phase-3/4 manual tool-coaching
- This wrapper is 100% generic (same for every task) — directly implementing Decision #6 (generalist workers)
- The `MESH_BUS_NAME` constant is `"MESH BUS"` (the MCP server name the model sees)

---

### 8. File Locking with TTL (Time-To-Live) ✅ IMPLEMENTED

**Decision:** Leader enforces file-level mutexes with automatic expiration.

**Rationale:**
- **Collision Prevention:** If Worker A and Worker B are both editing `auth.js`, they will overwrite each other (merge conflicts/corruption).
- **Crash Recovery:** If a worker dies mid-task, the lock wouldn't release. A TTL (e.g., 5 minutes) auto-expires stale locks so the Leader can reassign the task.

**Implementation (Aug 2026):**

Locks live in **SQLite** (`locks` table in `mesh_bus.db`), not `locks.json`. This is strictly better than a JSON file: atomic transactions (no TOCTOU races), no need for atomic-write hacks, already central state on the bus. Same semantics, more robust.

**API** (on `MessageBus`):
- `acquire_lock(path, ttl=300, task_id="")` → bool — atomic check-and-set with lazy GC of expired locks
- `acquire_locks(paths, ttl, task_id)` → (acquired, failed) — all-or-nothing; rolls back on partial conflict
- `release_lock(path)` → bool — holder-only release
- `break_lock(path)` → bool — force-release by leader (circuit-breaker for stuck workers)
- `check_lock(path)` → dict | None — inspect one lock
- `list_locks()` → list[dict] — all active (non-expired) locks
- `refresh_locks_owned(ttl)` → int — extend TTL on all locks I hold (called on heartbeat)

**Path normalization:** `os.path.normcase(os.path.normpath(...))` so `C:/Foo/Bar.js` and `c:\foo\bar.js` collide on Windows.

**Worker integration** (`QwenWorker._handle`):
- Task payload can declare `files: [...]` — worker auto-acquires locks on claim
- If any file is busy → `bus.nack(msg_id)` (task returns to pending, retried later)
- On CDP injection failure → release held locks before nack
- During idle heartbeat loop → `refresh_locks_owned()` extends TTL (keeps long-running Qwen work alive)

**MCP tools exposed:** `acquire_lock`, `release_lock`, `break_lock`, `list_locks`, `check_lock` — so Qwen agents (esp. the Phase 6 leader) can manage locks via tool calls.

**CLI:** `meshctl locks` lists active locks; `--break <path>` or `--break-all` force-release.

**Tests:** `tests/test_file_locks.py` — 10 tests covering acquire, contention, TTL expiry, atomic rollback, path normalization, refresh. All passing.

**Protocol:**
1. Task payload declares `files` array → worker acquires locks on claim (TTL default 300s).
2. If any file busy → nack, sleep 2s, retry (avoids tight polling).
3. Worker holds locks until TTL expires (refreshed on each idle heartbeat).
4. Leader (or `meshctl`) breaks locks via `break_lock` on worker crash or result receipt.
5. On successful task completion: leader releases locks (Phase 6 leader loop) OR TTL auto-expires.

---

### 9. Structured Output Protocol ✅ IMPLEMENTED

**Decision:** Workers return results in a strict JSON format, not free-form text.

**Rationale:**
- **Parseability:** The Leader (or a script) must be able to programmatically ingest results without fuzzy string matching.
- **Context Efficiency:** Workers are forced to distill thousands of lines of terminal output into a clean, actionable summary.

**Implementation (Aug 2026):**

**Schema defined in `qwenmesh/qwen_agent.py`:**
```python
STRUCTURED_RESULT_SCHEMA = {
    "status": "done",  # "done" | "partial" | "failed"
    "summary": "<1-3 sentence summary of what was accomplished>",
    "files_changed": ["<paths to files you modified>"],  # empty list if none
    "key_findings": "<key discoveries or important context, ≤500 tokens>",
    "next_steps": "<what should happen next, empty string if none>"
}
```

**`build_task_prompt()` now includes the schema template** in the MANDATORY REPORTING STEP:
- Provides explicit instructions for each field
- Explains the three valid `status` values (done/partial/failed)
- Enforces `files_changed` as a list (not a string)
- Limits `key_findings` to ≤500 tokens for context efficiency

**Parser in `qwenmesh/mesh_bus.py`:** `parse_structured_result()` handles multiple input formats:
1. **Dict with "status" key** → validate and normalize
2. **JSON string** → parse directly
3. **Markdown-fenced JSON** → extract from ````json ... ````
4. **Embedded JSON in prose** → extract first balanced `{...}` block
5. **Free-form text fallback** → wrap in schema with `_parsed: false`

**Normalization features:**
- Invalid `status` values (e.g., "success") → normalized to "done"
- `files_changed` as string → converted to list or empty list
- Missing fields → filled with defaults
- Long text → truncated to 500 chars
- Returns `_parsed: bool` to indicate parse success

**MCP tool integration:** Leader can call `parse_result` to normalize worker outputs before synthesis.

**Tests:** `tests/test_structured_output.py` — 13 tests covering prompt structure, parsing strategies, normalization, and fallback behavior. All passing.

**Usage:**
```python
# Worker returns structured result
result = {
    "status": "done",
    "summary": "Added JWT validation to auth endpoints",
    "files_changed": ["src/auth.js", "src/middleware.js"],
    "key_findings": "3 endpoints needed validation, token refresh still TODO",
    "next_steps": "Run integration tests on auth flow"
}

# Leader parses and validates
from qwenmesh.mesh_bus import parse_structured_result
parsed = parse_structured_result(result)
if parsed["status"] == "done" and parsed["_parsed"]:
    # Process successful result
    print(f"Modified {len(parsed['files_changed'])} files")
```

**Why this matters:**
- Leader can programmatically route based on `status` (done/partial/failed)
- `files_changed` enables automatic lock release (Design Decision #8 synergy)
- `key_findings` can be posted to Shared Knowledge Blackboard (Design Decision #12)
- `_parsed` flag helps Leader detect non-compliant workers and retry with clearer instructions
- Eliminates fuzzy string matching like "if 'success' in result" or regex extraction

---

### 10. Heartbeat & Progress Tracking

**Decision:** Workers report periodic "I'm alive" status, not just "Done" or "Failed".

**Rationale:**
- **Visibility:** Leader currently has no way to distinguish between "Worker is crunching a hard task" and "Worker is stuck in an infinite loop / crashed".
- **Safety Valve:** If a worker misses 3 consecutive heartbeats (e.g., 1 minute each), Leader assumes crash and triggers cleanup (kill process, break locks, reassign task).

**Protocol:**
- Small JSON payload pushed to the mesh bus every 60s:
  `{"task_id": "abc", "progress": "65%", "current_action": "Editing src/auth.js line 120"}`
- Leader aggregates these into a real-time dashboard/status view.

---

### 11. File Watchers (Event-Driven) ✅ IMPLEMENTED

**Decision:** Use filesystem event monitoring instead of aggressive polling for bus messages.

**Rationale:**
- **Resource Efficiency:** Constant polling (e.g., `await asyncio.sleep(poll_interval)`) burns CPU cycles and disk I/O, especially with 5+ agents.
- **Latency:** Event-driven watchers trigger instantly when a new message/task is written, dropping response time from `poll_interval` to near-zero.

**Implementation (Aug 2026):**

New module `qwenmesh/watcher.py` with `BusEventWaiter` class:

**Primary path: `watchdog.Observer`** (optional dependency)
- Uses native OS filesystem notification APIs:
  - Windows: `ReadDirectoryChangesW`
  - Linux: `inotify`
  - macOS: `FSEvents`
- Watches the data directory for changes to `mesh_bus.db` and `mesh_bus.db-wal`
- Near-zero latency, no polling at all

**Fallback path: lightweight polling thread** (no dependencies)
- Background daemon thread that stats the DB file + WAL file every 250ms
- Compares `(mtime_ns, size)` tuples to detect changes
- Still far better than the default 2s poll interval (8x reduction)
- Works out-of-the-box without installing `watchdog`

**Integration points:**
- `QwenWorker.run_forever()` — replaced `await asyncio.sleep(poll_interval)` with `await waiter.wait(timeout=poll_interval)`
- `PythonAgent.run_forever()` — same pattern
- `MissionController.run()` — same pattern (1s poll interval for leader)

**Usage:**
```python
from qwenmesh.watcher import BusEventWaiter

waiter = BusEventWaiter(bus.db_path)
await waiter.start()
try:
    while True:
        if await run_once() == 0:
            # Wait until DB changes OR timeout elapses
            fired = await waiter.wait(timeout=2.0)
            # fired=True → DB changed (another agent wrote to bus)
            # fired=False → timeout (safety net, no activity)
finally:
    await waiter.stop()
```

**API:**
- `BusEventWaiter(db_path, poll_interval_ms=250)` — constructor
- `await waiter.start()` — start background watcher (watchdog or fallback)
- `await waiter.wait(timeout) -> bool` — block until DB change or timeout; returns `True` if event fired, `False` on timeout
- `await waiter.stop()` — shut down cleanly (idempotent)
- `waiter.using_watchdog` — `True` if primary watchdog path is active

**Tests:** `tests/test_file_watchers.py` — 10 tests covering timeout behavior, DB change detection, lifecycle, integration with real `MessageBus`, edge cases. All passing.

**Why this matters:**
- Reduces wake-up latency from 2 seconds to ≤250ms (fallback) or <10ms (watchdog)
- Eliminates unnecessary SQLite connections + queries when no messages arrive
- `poll_interval` becomes a **safety net** (max wait) instead of the primary timing mechanism
- No mandatory new dependencies — works immediately with fallback path
- Users can `pip install watchdog` for even lower latency without code changes

---

### 12. Shared Knowledge Blackboard ✅ IMPLEMENTED

**Decision:** A shared state store (file/DB) where workers post non-critical discoveries for siblings to reuse.

**Rationale:**
- **Efficiency:** If Worker A discovers "API uses JWT auth tokens", Worker B shouldn't waste tokens re-discovering this by reading the same files.
- **Cross-Pollination:** Reduces redundant work and keeps all agents aligned on architectural context without flooding the Leader.

**Implementation (Aug 2026):**

Knowledge lives in **SQLite** (`knowledge` table in `mesh_bus.db`), not a JSON file — same atomic guarantees as locks, zero extra file I/O.

**Schema:**
```sql
CREATE TABLE knowledge (
    key TEXT PRIMARY KEY,          -- upsert key (e.g. "auth_strategy")
    value TEXT NOT NULL,           -- discovered fact
    source TEXT NOT NULL,          -- agent that posted it
    tags TEXT,                     -- comma-separated tags for filtering
    updated_at TEXT NOT NULL
);
```

**API** (on `MessageBus`):
- `post_knowledge(key, value, tags="")` → bool — INSERT OR REPLACE (upsert)
- `get_knowledge(key)` → dict | None — read one entry
- `list_knowledge(pattern="", tags="", limit=100)` → list[dict] — filter by SQL LIKE on key and/or tag substring; ordered by `updated_at DESC`
- `delete_knowledge(key, force=False)` → bool — **owner-only by default** (source must match `self.agent_id`); `force=True` for leader override
- `knowledge_summary(max_entries=20, max_chars=2000)` → str — formatted for prompt injection; returns `""` if empty

**MCP tools exposed:** `post_knowledge`, `read_knowledge`, `list_knowledge`, `delete_knowledge`, `knowledge_summary` — so workers and the leader can share discoveries via tool calls.

**CLI:** `meshctl knowledge` — list (default), `--post KEY --value V --tags T`, `--get KEY`, `--delete KEY [--force]`, `--summary [--limit N --max-chars N]`, `--pattern '%auth%'`, `--tags auth`.

**Synergies with other decisions:**
- **#8 (File Locks):** When a worker finishes a file-editing task, it can post `files_changed` to the blackboard so the next worker knows "this file was recently modified by A".
- **#9 (Structured Output):** The `key_findings` field in the structured result schema is the natural source for blackboard posts. The leader can parse `key_findings` and auto-post them to the blackboard.
- **#10 (Heartbeat):** Leader can inject `knowledge_summary()` into new task contexts to give workers fresh architectural context.

**Tests:** `tests/test_knowledge_blackboard.py` — 21 tests covering API, upsert, owner-only delete, force delete, pattern/tag filtering, summary formatting, and MCP tool callability. All passing.

**Usage:**
```powershell
# Post a discovery
& $py -m qwenmesh.meshctl knowledge --post "auth_strategy" --value "JWT (HS256)" --tags "auth,api"

# List all entries
& $py -m qwenmesh.meshctl knowledge

# Filter by key pattern
& $py -m qwenmesh.meshctl knowledge --pattern "%auth%"

# Get compact summary for prompt injection
& $py -m qwenmesh.meshctl knowledge --summary --limit 10

# Programmatic
bus = MessageBus("LEADER")
bus.post_knowledge("db_schema", "User(id, name, email)", tags="database")
summary = bus.knowledge_summary(max_entries=20)
# Inject `summary` into build_task_prompt() context
```

**Why this matters:**
- Eliminates redundant file reads across workers (saves tokens + time)
- Keeps all agents aligned on shared architectural context
- Leader can curate the blackboard (force-delete stale/wrong entries)
- Summary format is prompt-injection ready (no extra parsing needed)

---

## 🧠 Context for AI Assistants

If you're an AI assistant reading this to gain context:

1. **Always use `.venv\Scripts\python.exe`** — system python/py launchers are broken
2. **The mesh bus DB is `data/mesh_bus.db`** — don't delete while agents are running
3. **Qwen agents run on ports 9222-9227** — Agent G is on 9227 (pilot agent)
4. **Agent C is the leader** (will be in Phase 6)
5. **DOM extraction is the proven method** — model generates text, Python reads it from DOM
6. **Update blocks are active** — verified Aug 3, 2026
7. **4 accounts are in use** — B, C, D, F (A and G need login)
8. **Phase 6 is next** — multi-agent coordination with leader (C) + worker (G)

**Key files to read first:**
- `README.md` — quick start
- `qwenmesh/mesh_bus.py` — message bus API
- `qwenmesh/qwen_agent.py` — Phase 5 implementation (1041 lines)
- `tests/test_qwen_e2e_dom.py` — working E2E test

---

## 📊 Progress Tracking

| Phase | Status | Estimated Effort | Actual Effort |
|-------|--------|------------------|---------------|
| **1: MCP Foundation** | ✅ Complete | 2 hours | 2 hours |
| **2: SQLite Message Bus** | ✅ Complete | 3 hours | 3 hours |
| **3: Python Workers** | ✅ Complete | 2 hours | 2 hours |
| **4: Mission Controller** | ✅ Complete | 4 hours | 4 hours |
| **5: Qwen Agent (DOM)** | ✅ Complete | 6 hours | 8 hours |
| **6: Multi-Agent Coordination** | ✅ Complete | 2-3 hours | 3 hours |
| **7: Headless Workers** | ✅ Complete | 1-2 hours | 1 hour |
| **8: Production Hardening** | ✅ Complete | 4-6 hours | 6 hours |
| **9: Token Pool** | ⏳ Deferred | 6-8 hours | — |

**Total estimated remaining effort:** 6-8 hours (Phase 9 only — explicitly deferred)

---

## 🔧 Operational Procedures

### Starting the Mesh

```powershell
cd C:\Users\RAJEEV KUMAR\QwenMeshV2
$py = ".\.venv\Scripts\python.exe"

# 1. Start mesh bus (keep this terminal open)
& $py -m qwenmesh.mesh_bus --agent-id A

# 2. Start Python workers (one terminal each)
& $py -m qwenmesh.python_agent --agent-id PW1
& $py -m qwenmesh.python_agent --agent-id PW2

# 3. Start Qwen agents (one terminal each)
& $py -m qwenmesh.qwen_agent worker --agent-id C  # Leader (GUI visible)
& $py -m qwenmesh.qwen_agent worker --agent-id G  # Worker (will be headless in Phase 7)

# 4. Start monitor (watchdog)
& $py -m qwenmesh.monitor --interval 15
```

### Running a Mission

```powershell
# Run a YAML mission
& $py -m qwenmesh.meshctl mission run missions/sample_deterministic.yaml

# Check mission status
& $py -m qwenmesh.meshctl mission status <MISSION_ID>

# List all missions
& $py -m qwenmesh.meshctl mission list
```

### Checking Status

```powershell
# Bus stats, agent states, recent missions
& $py -m qwenmesh.meshctl status

# Registered agents + heartbeat status
& $py -m qwenmesh.meshctl agents

# Read an agent's inbox
& $py -m qwenmesh.meshctl read --agent C --limit 10 --ack
```

### Sending Manual Messages

```powershell
# Send a task to an agent
& $py -m qwenmesh.meshctl send --to G --text '{"task": "research quantum computing"}' --type task

# Send a chat message
& $py -m qwenmesh.meshctl send --to C --text "What's the status?" --type chat
```

### Update Block Maintenance

```powershell
# Re-apply update blocks (if Qwen updates slip through)
cd C:\Users\RAJEEV KUMAR\QwenMeshV2\scripts
powershell -ExecutionPolicy Bypass -File .\run_block_as_admin.ps1

# Verify blocks are active
powershell -ExecutionPolicy Bypass -File .\check_firewall.ps1
```

### Agent Login (for Agents A and G)

```powershell
# Run audit to see which agents need login
& $py scripts/audit_all_agents_v2.py

# For agents without tokens, manually:
# 1. Launch the agent GUI
# 2. Log in via the webview
# 3. Close the agent
# 4. The token is now stored in Network/Cookies
```

### Model Selection (One-Time Setup)

```powershell
# For each account, manually:
# 1. Launch any agent with that account's token
# 2. Open the model dropdown in the GUI
# 3. Select "Qwen 3.8 Max"
# 4. The preference is now stored server-side for that user_id
# 5. All future sessions with that account will use qwen3.8-max
```

---

## ⚠️ Known Issues & Mitigations

### 1. Qwen Auto-Updates
**Issue:** Qwen auto-updates from `download.qwen.ai` and `cdnwl.qwenlm.ai` would wipe our patches.

**Mitigation:** 3-layer defense (hosts + firewall + config patch) — fully implemented and verified.

**Recovery:** If updates slip through, run `scripts/run_block_as_admin.ps1` to re-apply blocks.

---

### 2. Model Cannot Access MESH BUS Tools
**Issue:** Qwen's cloud API only exposes built-in MCP servers, not custom ones like MESH BUS.

**Mitigation:** DOM extraction method — Python handles all bus I/O, model generates text only.

**Status:** ✅ Solved in Phase 5

---

### 3. Rate Limits on Qwen Accounts
**Issue:** Each account has daily rate limits that reset at 5:30 AM IST.

**Mitigation:** Phase 9 (token pool with rotation) — deferred until after Phases 6-8.

**Current workaround:** Use 4 different accounts (B, C, D, F) to spread load.

---

### 4. Agents A and G Not Logged In
**Issue:** Two agents have no auth tokens.

**Mitigation:** Log in manually via GUI before Phase 6 testing.

**Script:** `scripts/audit_all_agents_v2.py` shows which agents need login.

---

### 5. Zombie Mesh-Bus Processes
**Issue:** Every `mcp_client_update_config` push spawns a new stdio server without reaping old ones.

**Mitigation:** `ensure_bridge()` now skips config push if proxy is already connected.

**Cleanup:** `tests/_cleanup_tdirect.py` can kill zombie processes.

---

### 6. Race Conditions in E2E Tests
**Issue:** Bridge reloads page while prompt is being injected, causing task to be re-queued.

**Mitigation:** `inject_prompt()` now has page-ready gate + transient-CDP retry.

**Status:** ✅ Fixed in Phase 5

---

### 7. My Own Test Was Killing Generations
**Issue:** `unblock_chat()` clicked Stop every loop iteration, aborting the very answer it was waiting for.

**Mitigation:** Stop is now clicked once before sending the task, never during the wait.

**Status:** ✅ Fixed in Phase 5

---

### 8. Model Compliance (Skipped Tool Calls)
**Issue:** Model answered "PONG" in text but skipped the `send_message` call (fresh chat = no prior successful tool-call history).

**Mitigation:** Added idle-nudge: if chat goes idle 30s with no result, inject a "SYSTEM NOTICE: call send_message now with these exact args" follow-up.

**Status:** ✅ Fixed in Phase 5

---

## 📞 Support & Maintenance

**For questions or issues:**
1. Check this index.md for relevant section
2. Read the README.md for quick start
3. Run `meshctl status` to see current state
4. Check `data/logs/mesh_YYYYMMDD.log` for errors
5. Review the relevant test file to understand expected behavior

**To update this document:**
- Add new discoveries to "Key Discoveries & Mechanisms"
- Update phase status in "Completed Phases" and "Next Phases"
- Add new files to "File Inventory"
- Update progress tracking table

---

## 🎯 Current Status

**All phases complete (1–8):**
- ✅ Phase 1–5: Foundation, bus, workers, mission controller, Qwen DOM agent
- ✅ Phase 6: Multi-Agent Mesh Coordination
- ✅ Phase 7: Headless workers
- ✅ Phase 8: Production Hardening (self-healing, status panel, smart routing, retry logic, batch dispatch, dead-letter queue)

**Deferred:**
- ⏳ Phase 9: Token Pool & Rate Limit Management (scaling, 10-account pool with auto-rotation)

**Key constraints:**
- Agents A and G need manual login before Phase 6
- Model selection (qwen3.8-max) needs one-time GUI setup per account
- Update blocks must stay active (verify periodically)

---

**End of Index**

*This document is the single source of truth for QwenMesh V2. If you need context, start here.*

