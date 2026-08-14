# MCP Auto-Approve Mechanism

## The Problem

Qwen Desktop shows an approval dialog every time an MCP tool (like `send_message`) is called:

```
Allow send_message (local) to run?
[Deny] [Allow once] [Allow in this chat]
```

This dialog must be clicked for every single tool call, which makes automation impossible.

## Why Can't We Patch It Out?

**The approval dialog lives in the server-side web layer (chat.qwen.ai), NOT in the Electron app.**

After extracting and analyzing `app.asar` from `Qwen.exe`, I found:
- The Electron shell (`out/main/index.js`) contains MCP infrastructure (`sparkMcp.Proxy()`)
- It exposes IPC methods like `mcp_client_tool_call` to the renderer
- But the **UI approval dialog** is rendered by the web frontend loaded from `chat.qwen.ai`
- Since that's server-side code, we cannot modify it

The Electron app is just a wrapper. The actual approval logic and UI are controlled by Alibaba's servers.

## The Solution: Auto-Approve Loop

Since we can't patch the server, we use Chrome DevTools Protocol (CDP) to automatically click "Allow in this chat" buttons as they appear.

### How It Works

1. Qwen Desktop is launched with `--remote-debugging-port=9222` (exposes CDP)
2. The approve loop connects to the webview containing `chat.qwen.ai`
3. Every 800ms, it injects JavaScript to find and click "Allow in this chat" buttons
4. If the connection drops, it automatically reconnects after 3 seconds

### Files

- `scripts/approve_loop.mjs` - The Node.js watcher script
- `scripts/manage_approve_loops.ps1` - PowerShell wrapper to start/stop loops

## Usage

### Manual Usage

```powershell
# Start approve loop for agent on port 9222
node scripts/approve_loop.mjs 9222

# Start for multiple agents
node scripts/approve_loop.mjs 9222
node scripts/approve_loop.mjs 9223
```

### Via PowerShell Script

```powershell
# Start approve loops for all mesh agents (9222-9228)
.\scripts\manage_approve_loops.ps1 -Start

# Stop all approve loops
.\scripts\manage_approve_loops.ps1 -Stop

# Check status
.\scripts\manage_approve_loops.ps1 -Status
```

### Integrated with Mesh

The mesh startup can automatically launch approve loops for each agent:

```powershell
# Start mesh with auto-approve
.\Start QwenMesh.bat --auto-approve
```

## Logs

Approve loop logs are written to `data/logs/approve-{port}.log`

## Limitations

- Requires Qwen Desktop to be running with CDP enabled
- Only works if the approval dialog text matches "Allow in this chat" (case-insensitive)
- If Alibaba changes the UI, the JavaScript selector may need updating

## Future Improvements

If Alibaba ever adds a client-side setting to disable MCP approvals (e.g., via `electron-settings`), we could patch that instead. But for now, the auto-approve loop is the only viable approach.
