"""Quick unit test for the new structured output protocol.

Tests that:
1. The structured prompt is correctly formatted
2. JSON extraction works for various response formats
3. The mesh payload is correctly structured
"""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.structured_output import (
    build_structured_task_prompt,
    extract_structured_result,
    wrap_for_mesh,
)

print("=" * 70)
print("STRUCTURED OUTPUT PROTOCOL - UNIT TEST")
print("=" * 70)

# Test 1: Build prompt
print("\n[TEST 1] Build structured prompt...")
task = {
    "task_id": "test_123",
    "mission_id": "m_test",
    "report_to": "C",
    "prompt": "What is 2^10?",
}
prompt = build_structured_task_prompt(task, "B", "MESH BUS")
assert "MESH_RESULT" in prompt
assert "2^10" in prompt
assert "mesh_result" in prompt
print("  [PASS] Prompt contains expected markers")
print(f"  Prompt length: {len(prompt)} chars")

# Test 2: Extract from perfect response
print("\n[TEST 2] Extract from perfect structured response...")
perfect = """Here is the answer:

```MESH_RESULT
{
  "mesh_result": true,
  "status": "done",
  "summary": "Computed 2^10 = 1024",
  "answer": "1024",
  "files_changed": [],
  "key_findings": "2^10 = 1024",
  "next_steps": ""
}
```
"""
result = extract_structured_result(perfect)
assert result is not None
assert result["mesh_result"] is True
assert result["status"] == "done"
assert result["answer"] == "1024"
print("  [PASS] Extracted structured result correctly")
print(f"  answer: {result['answer']}")

# Test 3: Extract with extra text
print("\n[TEST 3] Extract with extra explanation text...")
with_extra = """Let me calculate this step by step.

2^10 = 2 × 2 × 2 × 2 × 2 × 2 × 2 × 2 × 2 × 2

Working through it:
2^1 = 2
2^2 = 4
2^3 = 8
2^4 = 16
2^5 = 32
2^6 = 64
2^7 = 128
2^8 = 256
2^9 = 512
2^10 = 1024

So 2^10 equals 1024.

```MESH_RESULT
{
  "mesh_result": true,
  "status": "done",
  "summary": "2^10 = 1024, calculated step by step",
  "answer": "1024",
  "files_changed": [],
  "key_findings": "Power calculation verified through iteration",
  "next_steps": ""
}
```

Hope this helps!
"""
result = extract_structured_result(with_extra)
assert result is not None
assert result["answer"] == "1024"
print("  [PASS] Extracted from response with extra text")

# Test 4: Fallback to plain text
print("\n[TEST 4] Fallback for plain text response...")
plain = "The answer is 1024."
result = extract_structured_result(plain)
assert result is None  # No structured result found
wrapped = wrap_for_mesh(plain, "B", "test_123", "m_test")
assert wrapped["structured"] is False
assert "1024" in wrapped["result"]["answer"]
print("  [PASS] Fallback to plain text works")
print(f"  answer: {wrapped['result']['answer']}")

# Test 5: Handle JSON without markers
print("\n[TEST 5] Handle JSON without MESH_RESULT markers...")
no_markers = """
{
  "mesh_result": true,
  "status": "done",
  "summary": "Simple answer",
  "answer": "42",
  "files_changed": [],
  "key_findings": "The answer to everything",
  "next_steps": ""
}
"""
result = extract_structured_result(no_markers)
assert result is not None
assert result["answer"] == "42"
print("  [PASS] Extracted JSON without explicit markers")

# Test 6: Handle failed status
print("\n[TEST 6] Handle failed status...")
failed = """I couldn't complete this task.

```MESH_RESULT
{
  "mesh_result": true,
  "status": "failed",
  "summary": "Could not access the required resource",
  "answer": "",
  "files_changed": [],
  "key_findings": "Network timeout when accessing API",
  "next_steps": "Retry with different endpoint"
}
```
"""
result = extract_structured_result(failed)
assert result is not None
assert result["status"] == "failed"
print("  [PASS] Failed status handled correctly")

# Test 7: Handle partial status
print("\n[TEST 7] Handle partial status...")
partial = """I partially completed the task.

```MESH_RESULT
{
  "mesh_result": true,
  "status": "partial",
  "summary": "Added auth validation but tests still pending",
  "answer": "Partial implementation complete",
  "files_changed": ["src/auth.js"],
  "key_findings": "JWT validation works for HS256",
  "next_steps": "Write unit tests for auth module"
}
```
"""
result = extract_structured_result(partial)
assert result is not None
assert result["status"] == "partial"
assert "src/auth.js" in result["files_changed"]
print("  [PASS] Partial status handled correctly")

print("\n" + "=" * 70)
print("ALL TESTS PASSED!")
print("=" * 70)
