"""Diagnostic: does Qwen now call send_message natively via MCP?

This script injects a task into agent B WITHOUT the DOM extraction
fallback. If Qwen calls the send_message MCP tool, we will see a
result message in the database. If not, we won't.

Run: python scripts/mcp_native_test.py
"""
import asyncio
import json
import sys
import time
import uuid

sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.qwen_agent import (
    build_task_prompt,
    ensure_bridge,
    inject_prompt,
    wait_for_answer,
    get_agent,
)

AGENT = "B"
PORT = 9223


async def main():
    bus = MessageBus(AGENT)
    spec = get_agent(AGENT)
    task_id = f"native_test_{uuid.uuid4().hex[:8]}"
    mission_id = f"mcp_test_{int(time.time())}"
    marker = uuid.uuid4().hex[:6]  # unique marker to identify this test

    print("=" * 70)
    print(f"NATIVE MCP TEST — agent {AGENT}, task_id={task_id}")
    print(f"marker: {marker}")
    print("=" * 70)

    # 1. Ensure bridge is active on agent B
    print("\n[1] Ensuring mesh bridge is active on agent B...")
    bridge_info = await ensure_bridge(PORT, AGENT, reload_on_change=False)
    tools = bridge_info.get("tools", [])
    print(f"    bridge OK: {len(tools)} tools registered")
    has_send = "send_message" in tools
    print(f"    send_message tool available: {has_send}")
    if not has_send:
        print("    [WARN] send_message not in tool list — MCP likely won't work")

    # 2. Build the task prompt with a unique marker
    task = {
        "task_id": task_id,
        "mission_id": mission_id,
        "report_to": "C",
        "prompt": (
            f"What is 7 + 5? Reply with only the number. "
            f"(Test marker: {marker})"
        ),
    }
    prompt = build_task_prompt(task, AGENT)
    print(f"\n[2] Built prompt ({len(prompt)} chars), marker={marker}")

    # 3. Record the timestamp BEFORE injection
    # We'll look for result messages created AFTER this time
    t_before = time.time()
    print(f"\n[3] Injection timestamp: {t_before:.2f}")

    # 4. Inject the prompt
    print("\n[4] Injecting prompt into Qwen agent B...")
    inject_result = await inject_prompt(PORT, prompt)
    print(f"    inject result: {inject_result}")

    # 5. Wait for Qwen to finish generating
    print("\n[5] Waiting for Qwen to finish generating (up to 120s)...")
    answer_info = await wait_for_answer(PORT, timeout_s=120.0, poll_s=3.0)
    if answer_info:
        print(f"    Qwen finished! Text: {answer_info.get('text', '')[:100]}")
    else:
        print("    [TIMEOUT] Qwen did not finish within 120s")

    # 6. Sleep to allow send_message to propagate through MCP → DB
    print("\n[6] Waiting 8s for send_message MCP call to propagate to DB...")
    await asyncio.sleep(8)

    # 7. Query the DB for result messages from B created after injection
    t_after = time.time()
    print(f"\n[7] Checking messages table for result from B...")
    print(f"    Looking for: from_agent=B, msg_type='result', created_at > {t_before:.2f}")

    with bus._connect() as conn:
        # Convert t_before to a datetime string for comparison
        from datetime import datetime, timezone
        cutoff = datetime.fromtimestamp(t_before, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        # Find result messages from B created after the injection
        rows = conn.execute(
            "SELECT msg_id, from_agent, to_agent, msg_type, mission_id, "
            "       created_at, payload "
            "FROM messages "
            "WHERE from_agent=? AND msg_type='result' "
            "  AND created_at >= ? "
            "ORDER BY created_at DESC",
            (AGENT, cutoff),
        ).fetchall()

    print(f"    Found {len(rows)} result message(s) from B after injection:")
    for r in rows:
        r_dict = dict(r)
        print(f"    - {r_dict['msg_id'][:12]} → {r_dict['to_agent']} "
              f"@ {r_dict['created_at'][:19]}")
        try:
            payload = json.loads(r_dict["payload"])
            print(f"      mission: {payload.get('mission_id')}")
            result = payload.get("result", {})
            print(f"      status: {result.get('status')}")
            print(f"      summary: {result.get('summary', '')[:120]}")
            findings = result.get("key_findings", "")
            print(f"      key_findings: {findings[:120]}")
        except Exception as e:
            print(f"      [error parsing payload: {e}]")

    # 8. Verdict
    native_works = any(
        json.loads(dict(r).get("payload", "{}")).get("mission_id") == mission_id
        for r in rows
        if dict(r).get("payload")
    )

    print("\n" + "=" * 70)
    if native_works:
        print("  ✅ SUCCESS: Qwen called send_message natively via MCP!")
        print(f"     Mission {mission_id} received a proper result from agent B.")
        print("     The MCP tool selection is now working correctly.")
    else:
        print("  ❌ NOT YET: Qwen did not call send_message via MCP.")
        print(f"     No result message found for mission {mission_id}.")
        print("     The DOM extraction fallback is still needed.")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
