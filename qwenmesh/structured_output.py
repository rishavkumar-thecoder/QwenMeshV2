"""Structured Output Protocol for Qwen Mesh.

Since Qwen's cloud model cannot directly call local MCP tools, we use
a structured output protocol where:

1. The task prompt asks Qwen to wrap its result in a specific JSON format
2. We parse the output from the DOM and extract the structured result
3. We send the result via the mesh bus ourselves

This is more reliable than DOM extraction of free-form text.

Output Format (Qwen is asked to produce):
```json
{
  "mesh_result": true,
  "status": "done|partial|failed",
  "summary": "...",
  "answer": "...",
  "files_changed": [],
  "key_findings": "...",
  "next_steps": "..."
}
```

The markers ```MESH_RESULT and ``` help us locate the JSON block
even if Qwen adds explanation text around it.
"""
from __future__ import annotations

import json
import re
from typing import Optional


# Markers that Qwen should wrap around its result
RESULT_START_MARKER = "```MESH_RESULT"
RESULT_END_MARKER = "```"


def build_structured_task_prompt(
    task: dict,
    agent_id: str,
    mesh_bus_name: str = "MESH BUS",
) -> str:
    """Build a task prompt that asks Qwen for structured JSON output.
    
    This replaces the current approach that asks Qwen to call send_message
    (which doesn't work because Qwen's cloud model can't see local MCP tools).
    """
    task_id = task.get("task_id", "?")
    mission = task.get("mission_id") or ""
    report_to = task.get("report_to", "CTRL")
    prompt = task.get("prompt", "")
    
    return f"""[MESH TASK {task_id} | mission: {mission or '-'}]

{prompt}

=== RESPONSE FORMAT REQUIREMENTS (CRITICAL) ===

After completing the task above, you MUST provide your result in the EXACT format below.
This is the ONLY way your result reaches the mesh coordinator.

Wrap your response like this (including the markers):

{RESULT_START_MARKER}
{{
  "mesh_result": true,
  "status": "done",
  "summary": "Brief 1-3 sentence summary of what you accomplished",
  "answer": "The direct answer to the task (if applicable)",
  "files_changed": ["list", "of", "file", "paths", "modified"],
  "key_findings": "Important discoveries or context (keep under 500 tokens)",
  "next_steps": "What should happen next, or empty string"
}}
{RESULT_END_MARKER}

Field descriptions:
- status: "done" for success, "partial" for incomplete, "failed" for errors
- summary: 1-3 sentences describing what you accomplished
- answer: The direct answer to the task question (e.g., "1024" for "What is 2^10?")
- files_changed: List of file paths you modified (empty list if none)
- key_findings: Important discoveries or context
- next_steps: What should happen next

Example for task "What is 2^10?":

{RESULT_START_MARKER}
{{
  "mesh_result": true,
  "status": "done",
  "summary": "Computed 2^10 = 1024",
  "answer": "1024",
  "files_changed": [],
  "key_findings": "2^10 = 1024",
  "next_steps": ""
}}
{RESULT_END_MARKER}

You may add explanation text BEFORE the result block, but the {RESULT_START_MARKER}...{RESULT_END_MARKER} block MUST be present at the END of your response.
"""


def extract_structured_result(text: str) -> Optional[dict]:
    """Extract a structured result from Qwen's response text.
    
    Looks for the MESH_RESULT block and parses it.
    
    Returns:
        Parsed dict if found, None otherwise.
    """
    if not text:
        return None
    
    # Strategy 1: Look for marked block
    # Pattern: ```MESH_RESULT\n{...}\n```
    pattern = r'```MESH_RESULT\s*\n?(\{[^`]*?\})\s*\n?```'
    match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    
    if match:
        json_str = match.group(1).strip()
        try:
            result = json.loads(json_str)
            if result.get("mesh_result") is True:
                return result
        except json.JSONDecodeError:
            pass
    
    # Strategy 2: Look for any JSON block with mesh_result: true
    # This handles cases where Qwen uses slightly different markers
    json_blocks = re.findall(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', text)
    for block in json_blocks:
        try:
            result = json.loads(block)
            if isinstance(result, dict) and result.get("mesh_result") is True:
                return result
        except json.JSONDecodeError:
            continue
    
    # Strategy 3: Look for mesh_result anywhere (handles partial matches)
    if '"mesh_result"' in text.lower() and '"status"' in text.lower():
        # Try to find the JSON object containing these keys
        start = text.find('{')
        if start >= 0:
            # Find matching closing brace (simple approach)
            brace_count = 0
            for i, char in enumerate(text[start:], start):
                if char == '{':
                    brace_count += 1
                elif char == '}':
                    brace_count -= 1
                    if brace_count == 0:
                        try:
                            result = json.loads(text[start:i+1])
                            if result.get("mesh_result") is True:
                                return result
                        except json.JSONDecodeError:
                            pass
                        break
    
    return None


def wrap_for_mesh(
    text: str,
    agent_id: str,
    task_id: str,
    mission_id: str,
) -> dict:
    """Wrap extracted text into a mesh-compatible result payload.
    
    If structured extraction succeeded, uses that directly.
    Otherwise, wraps the raw text in a default structure.
    """
    structured = extract_structured_result(text)
    
    if structured:
        # Extract the answer field (could be "answer" or in "summary")
        answer = structured.get("answer", "")
        summary = structured.get("summary", "")
        
        return {
            "task_id": task_id,
            "status": structured.get("status", "done"),
            "agent": agent_id,
            "mission_id": mission_id,
            "result": {
                "status": structured.get("status", "done"),
                "summary": summary or answer,
                "answer": answer,
                "files_changed": structured.get("files_changed", []),
                "key_findings": structured.get("key_findings", ""),
                "next_steps": structured.get("next_steps", ""),
            },
            "structured": True,
        }
    else:
        # Fallback: wrap raw text
        truncated = text[:500] if text else ""
        return {
            "task_id": task_id,
            "status": "done",
            "agent": agent_id,
            "mission_id": mission_id,
            "result": {
                "status": "done",
                "summary": truncated,
                "answer": truncated,
                "files_changed": [],
                "key_findings": text,
                "next_steps": "",
            },
            "structured": False,
        }


# ============================================================================
# Testing
# ============================================================================

if __name__ == "__main__":
    # Force UTF-8 output for Windows console
    import sys
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')
    
    # Test cases
    test_cases = [
        # Case 1: Perfect structured output
        """Here's my answer:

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
```""",
        # Case 2: With extra explanation
        """Let me calculate this.

2^10 = 2 × 2 × 2 × 2 × 2 × 2 × 2 × 2 × 2 × 2 = 1024

```MESH_RESULT
{
  "mesh_result": true,
  "status": "done",
  "summary": "2^10 equals 1024",
  "answer": "1024",
  "files_changed": [],
  "key_findings": "Power calculation verified",
  "next_steps": ""
}
```""",
        # Case 3: Plain text fallback
        """The answer is 1024.""",
    ]
    
    for i, tc in enumerate(test_cases, 1):
        print(f"\n{'='*60}")
        print(f"Test case {i}:")
        print(f"{'='*60}")
        result = extract_structured_result(tc)
        if result:
            print(f"✅ Structured extraction succeeded!")
            print(f"   Status: {result.get('status')}")
            print(f"   Answer: {result.get('answer')}")
        else:
            print(f"❌ Structured extraction failed (will use fallback)")
            wrapped = wrap_for_mesh(tc, "B", "test_123", "m_test")
            print(f"   Fallback result: {wrapped['result']['summary'][:50]}")
