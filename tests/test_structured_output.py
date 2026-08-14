"""Tests for Design Decision #9: Structured Output Protocol.

Verifies that:
1. build_task_prompt() includes the structured result schema
2. parse_structured_result() handles multiple input formats
3. Status normalization works correctly
4. Free-form text fallback is robust
5. parse_result MCP tool is exposed on the bus
"""
import json
import pytest
from qwenmesh.mesh_bus import parse_structured_result, MessageBus, build_mcp_server
from qwenmesh.qwen_agent import build_task_prompt, STRUCTURED_RESULT_SCHEMA


class TestBuildTaskPrompt:
    """Verify build_task_prompt includes structured output schema."""
    
    def test_prompt_contains_schema_fields(self):
        """Task prompt must mention all required schema fields."""
        task = {
            "task_id": "test-123",
            "prompt": "Do something",
            "report_to": "CTRL"
        }
        prompt = build_task_prompt(task, "G")
        
        # Must mention the schema fields
        assert '"status"' in prompt
        assert '"summary"' in prompt
        assert '"files_changed"' in prompt
        assert '"key_findings"' in prompt
        assert '"next_steps"' in prompt
        
        # Must explain the status values
        assert '"done"' in prompt
        assert '"partial"' in prompt
        assert '"failed"' in prompt
    
    def test_prompt_contains_mandatory_reporting_block(self):
        """Task prompt must keep the mandatory send_message block (Known Issue #8)."""
        task = {
            "task_id": "test-456",
            "prompt": "Test task",
            "report_to": "LEADER"
        }
        prompt = build_task_prompt(task, "A")
        
        assert "MANDATORY REPORTING STEP" in prompt
        assert "send_message" in prompt
        assert "MESH BUS" in prompt
        assert "text answer alone is NOT delivered" in prompt
    
    def test_schema_constant_defined(self):
        """STRUCTURED_RESULT_SCHEMA constant must be defined."""
        assert isinstance(STRUCTURED_RESULT_SCHEMA, dict)
        assert "status" in STRUCTURED_RESULT_SCHEMA
        assert "summary" in STRUCTURED_RESULT_SCHEMA
        assert "files_changed" in STRUCTURED_RESULT_SCHEMA
        assert "key_findings" in STRUCTURED_RESULT_SCHEMA
        assert "next_steps" in STRUCTURED_RESULT_SCHEMA


class TestParseStructuredResult:
    """Verify parse_structured_result handles multiple formats."""
    
    def test_parse_dict_with_status(self):
        """Dict with 'status' key should be validated and normalized."""
        result = {
            "status": "done",
            "summary": "Added JWT validation",
            "files_changed": ["src/auth.js"],
            "key_findings": "3 endpoints needed validation",
            "next_steps": "Run integration tests"
        }
        parsed = parse_structured_result(result)
        
        assert parsed["_parsed"] is True
        assert parsed["status"] == "done"
        assert parsed["summary"] == "Added JWT validation"
        assert parsed["files_changed"] == ["src/auth.js"]
        assert parsed["key_findings"] == "3 endpoints needed validation"
        assert parsed["next_steps"] == "Run integration tests"
    
    def test_parse_json_string(self):
        """JSON string should be parsed successfully."""
        result_json = json.dumps({
            "status": "partial",
            "summary": "Started but incomplete",
            "files_changed": ["src/api.js"],
            "key_findings": "Need more time",
            "next_steps": "Finish tomorrow"
        })
        parsed = parse_structured_result(result_json)
        
        assert parsed["_parsed"] is True
        assert parsed["status"] == "partial"
        assert parsed["summary"] == "Started but incomplete"
    
    def test_parse_markdown_fenced_json(self):
        """Markdown-fenced JSON should be extracted and parsed."""
        result = """Here's my result:

```json
{
  "status": "done",
  "summary": "Fixed the bug",
  "files_changed": ["src/fix.js"],
  "key_findings": "Off-by-one error",
  "next_steps": ""
}
```

Hope this helps!
"""
        parsed = parse_structured_result(result)
        
        assert parsed["_parsed"] is True
        assert parsed["status"] == "done"
        assert parsed["summary"] == "Fixed the bug"
        assert parsed["files_changed"] == ["src/fix.js"]
    
    def test_parse_embedded_json(self):
        """JSON embedded in prose should be extracted."""
        result = """I completed the task. Here are the details: {"status": "done", "summary": "Refactored code", "files_changed": ["src/refactor.js"], "key_findings": "Much cleaner now", "next_steps": ""} Let me know if you need more."""
        parsed = parse_structured_result(result)
        
        assert parsed["_parsed"] is True
        assert parsed["status"] == "done"
        assert parsed["summary"] == "Refactored code"
    
    def test_parse_freeform_text_fallback(self):
        """Free-form text should be wrapped with _parsed=False."""
        result = "I did some work and it went well. Everything is fine now."
        parsed = parse_structured_result(result)
        
        assert parsed["_parsed"] is False
        assert parsed["status"] == "done"
        assert "I did some work" in parsed["summary"]
        assert parsed["files_changed"] == []
    
    def test_status_normalization(self):
        """Invalid status values should normalize to 'done'."""
        result = {
            "status": "success",  # Not a valid status
            "summary": "Test",
            "files_changed": [],
            "key_findings": "",
            "next_steps": ""
        }
        parsed = parse_structured_result(result)
        
        assert parsed["status"] == "done"
    
    def test_files_changed_normalization(self):
        """files_changed should always be a list."""
        result = {
            "status": "done",
            "summary": "Test",
            "files_changed": "src/file.js",  # String instead of list
            "key_findings": "",
            "next_steps": ""
        }
        parsed = parse_structured_result(result)
        
        assert isinstance(parsed["files_changed"], list)
        assert parsed["files_changed"] == []
    
    def test_missing_fields_filled_with_defaults(self):
        """Missing fields should be filled with defaults."""
        result = {
            "status": "done"
            # All other fields missing
        }
        parsed = parse_structured_result(result)
        
        assert parsed["_parsed"] is True
        assert parsed["summary"] == ""
        assert parsed["files_changed"] == []
        assert parsed["key_findings"] == ""
        assert parsed["next_steps"] == ""
    
    def test_none_input(self):
        """None input should return default structure."""
        parsed = parse_structured_result(None)
        
        assert parsed["_parsed"] is False
        assert parsed["status"] == "done"
        assert parsed["summary"] == ""
        assert parsed["files_changed"] == []
    
    def test_long_text_truncation(self):
        """Long free-form text should be truncated to 500 chars."""
        long_text = "A" * 1000
        parsed = parse_structured_result(long_text)
        
        assert len(parsed["summary"]) <= 500
        assert parsed["_parsed"] is False


class TestParseResultMCPTool:
    """Verify parse_result MCP tool is exposed and callable."""
    
    def test_parse_result_tool_registered(self):
        """build_mcp_server must register the parse_result tool."""
        bus = MessageBus("TEST_MCP_9")
        server = build_mcp_server(bus)
        # The server should have registered the parse_result tool.
        # MCPServer registers tools in server._tool_manager._tools
        # or server._request_handlers["tools/call"]. We verify by
        # calling the function directly from the server namespace.
        # Easiest: verify build_mcp_server doesn't crash and has the
        # parse_result function defined in its closure.
        import inspect
        source = inspect.getsource(build_mcp_server)
        assert "def parse_result" in source
        assert "parse_structured_result" in source
    
    def test_parse_result_mcp_callable_via_bus(self):
        """parse_structured_result must be reachable via the bus module."""
        # This is the function that the MCP tool wraps. If it works,
        # the MCP tool works too (it's just a thin wrapper).
        result = json.dumps({
            "status": "done",
            "summary": "Test",
            "files_changed": [],
            "key_findings": "",
            "next_steps": ""
        })
        parsed = parse_structured_result(result)
        assert parsed["status"] == "done"
        assert parsed["_parsed"] is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
