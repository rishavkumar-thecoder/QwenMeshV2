"""Test: Send a structured prompt directly to Qwen B and see what it outputs."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from qwenmesh.qwen_agent import inject_prompt, wait_for_answer
from qwenmesh.structured_output import build_structured_task_prompt

async def main():
    print("="*60)
    print("Testing structured output prompt on Agent B (port 9223)")
    print("="*60)
    
    # Build a test task
    test_task = {
        "task_id": "test_struct_001",
        "prompt": "What is 2^10? Calculate the power of 2 to the 10th.",
        "mission_id": "test_mission",
        "report_to": "C"
    }
    
    # Build the structured prompt
    prompt = build_structured_task_prompt(test_task, "B", "MESH BUS")
    
    print("\n--- Structured Prompt (first 500 chars) ---")
    print(prompt[:500])
    print(f"\n... (total length: {len(prompt)} chars)")
    print("\n--- Sending to Qwen B ---")
    
    # Inject the prompt
    result = await inject_prompt(9223, prompt)
    print(f"[OK] Prompt injected: {result}")
    
    # Wait for answer
    print("\n[WAIT] Waiting for Qwen to finish (up to 120s)...")
    answer_info = await wait_for_answer(9223, timeout_s=120.0, poll_s=3.0)
    
    if answer_info:
        text = answer_info.get("text", "")
        print(f"\n[OK] Qwen finished generating")
        print(f"     Length: {len(text)} chars")
        print(f"\n--- Qwen's Response ---")
        print(text)
        
        # Check for MESH_RESULT
        if "MESH_RESULT" in text:
            print("\n[SUCCESS] MESH_RESULT marker found in response!")
        else:
            print("\n[FAIL] MESH_RESULT marker NOT found in response")
            print("       Qwen did not follow the structured output format")
    else:
        print("\n[TIMEOUT] Qwen did not finish within 120 seconds")

if __name__ == "__main__":
    asyncio.run(main())
