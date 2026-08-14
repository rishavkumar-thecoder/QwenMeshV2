"""Tests for CDP-based Log Aggregator (Phase 8)."""
import asyncio
import json
import logging
import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from qwenmesh.log_aggregator import LogAggregator, DEFAULT_LOG_FILE


class TestLogAggregator:
    """Test the centralized log collector."""

    def test_log_aggregator_initialization(self, tmp_path):
        """LogAggregator sets up file and stdout handlers."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        assert agg.log_file == log_file
        assert agg.logger.name == "MeshLogAggregator"
        assert len(agg.logger.handlers) == 2  # file + stdout
        assert agg._clients == {}
        assert agg._active is False

    def test_handle_console_log(self, tmp_path):
        """_handle_console routes console.log correctly."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "type": "log",
            "args": [
                {"type": "string", "value": "Hello"},
                {"type": "string", "value": "world"}
            ]
        }
        agg._handle_console("G", params, {"agent": "G"})
        
        content = log_file.read_text(encoding="utf-8")
        assert "[INFO]" in content
        assert "[G]" in content
        assert "Hello world" in content

    def test_handle_console_error(self, tmp_path):
        """_handle_console routes console.error to ERROR level."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "type": "error",
            "args": [{"type": "string", "value": "Something failed"}]
        }
        agg._handle_console("A", params, {"agent": "A"})
        
        content = log_file.read_text(encoding="utf-8")
        assert "[ERROR]" in content
        assert "[A]" in content
        assert "Something failed" in content

    def test_handle_console_warning(self, tmp_path):
        """_handle_console routes console.warn to WARNING level."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "type": "warning",
            "args": [{"type": "string", "value": "Deprecated API"}]
        }
        agg._handle_console("B", params, {"agent": "B"})
        
        content = log_file.read_text(encoding="utf-8")
        assert "[WARNING]" in content
        assert "Deprecated API" in content

    def test_handle_exception(self, tmp_path):
        """_handle_exception logs uncaught JS exceptions."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "exceptionDetails": {
                "text": "Uncaught TypeError",
                "exception": {
                    "description": "Cannot read property 'x' of undefined"
                }
            }
        }
        agg._handle_exception("C", params, {"agent": "C"})
        
        content = log_file.read_text(encoding="utf-8")
        assert "[ERROR]" in content
        assert "EXCEPTION:" in content
        assert "Uncaught TypeError" in content
        assert "Cannot read property" in content

    def test_handle_log_entry(self, tmp_path):
        """_handle_log_entry processes browser-level Log.entryAdded events."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "entry": {
                "level": "error",
                "source": "network",
                "text": "Failed to load resource: 404"
            }
        }
        agg._handle_log_entry("D", params, {"agent": "D"})
        
        content = log_file.read_text(encoding="utf-8")
        assert "[ERROR]" in content
        assert "[network]" in content
        assert "Failed to load resource: 404" in content

    def test_handle_cdp_event_routing(self, tmp_path):
        """_handle_cdp_event dispatches to the correct handler."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        # Mock the individual handlers to verify they're called
        agg._handle_console = MagicMock()
        agg._handle_exception = MagicMock()
        agg._handle_log_entry = MagicMock()
        
        # Console event
        agg._handle_cdp_event("G", {
            "method": "Runtime.consoleAPICalled",
            "params": {"type": "log", "args": []}
        })
        agg._handle_console.assert_called_once()
        
        # Exception event
        agg._handle_cdp_event("G", {
            "method": "Runtime.exceptionThrown",
            "params": {}
        })
        agg._handle_exception.assert_called_once()
        
        # Log entry event
        agg._handle_cdp_event("G", {
            "method": "Log.entryAdded",
            "params": {}
        })
        agg._handle_log_entry.assert_called_once()
        
        # Unknown event (should not call any handler)
        agg._handle_cdp_event("G", {
            "method": "Page.frameNavigated",
            "params": {}
        })
        # Still 1 call each from above

    @pytest.mark.asyncio
    async def test_detach_agent(self, tmp_path):
        """detach_agent closes the CDP connection and removes it."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        mock_cdp = AsyncMock()
        agg._clients["G"] = mock_cdp
        
        await agg.detach_agent("G")
        
        mock_cdp.close.assert_called_once()
        assert "G" not in agg._clients

    @pytest.mark.asyncio
    async def test_close_all(self, tmp_path):
        """close_all detaches all agents."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        mock_cdp1 = AsyncMock()
        mock_cdp2 = AsyncMock()
        agg._clients = {"A": mock_cdp1, "B": mock_cdp2}
        
        await agg.close_all()
        
        mock_cdp1.close.assert_called_once()
        mock_cdp2.close.assert_called_once()
        assert agg._clients == {}
        assert agg._active is False

    def test_rotating_file_handler_config(self, tmp_path):
        """LogAggregator uses RotatingFileHandler with correct settings."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        from logging.handlers import RotatingFileHandler
        file_handlers = [h for h in agg.logger.handlers
                         if isinstance(h, RotatingFileHandler)]
        assert len(file_handlers) == 1
        
        fh = file_handlers[0]
        assert fh.maxBytes == 5 * 1024 * 1024  # 5MB
        assert fh.backupCount == 3

    def test_log_format_includes_agent(self, tmp_path):
        """Log format includes timestamp, level, agent, and message."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "type": "info",
            "args": [{"type": "string", "value": "Test message"}]
        }
        agg._handle_console("F", params, {"agent": "F"})
        
        content = log_file.read_text(encoding="utf-8")
        # Check format: [YYYY-MM-DD HH:MM:SS] [LEVEL] [AGENT] message
        assert "[INFO]" in content
        assert "[F]" in content
        assert "Test message" in content
        # Date format check (rough)
        assert "[20" in content  # Starts with [2026-...

    def test_handle_console_mixed_args(self, tmp_path):
        """_handle_console correctly joins mixed argument types."""
        log_file = tmp_path / "test.log"
        agg = LogAggregator(log_file=log_file)
        
        params = {
            "type": "log",
            "args": [
                {"type": "string", "value": "Count:"},
                {"type": "number", "value": 42},
                {"type": "object", "description": "Object"}
            ]
        }
        agg._handle_console("G", params, {"agent": "G"})
        
        content = log_file.read_text(encoding="utf-8")
        assert "Count: 42 Object" in content


class TestCdpClientEvents:
    """Test CdpClient event dispatching."""

    def test_cdp_client_has_event_handlers_list(self):
        """CdpClient initializes with an empty event handler list."""
        from qwenmesh.qwen_agent import CdpClient
        cdp = CdpClient(port=9222)
        assert hasattr(cdp, "_event_handlers")
        assert cdp._event_handlers == []

    def test_cdp_client_on_event_registers_handler(self):
        """on_event() adds a callback to the handler list."""
        from qwenmesh.qwen_agent import CdpClient
        cdp = CdpClient(port=9222)
        
        def my_handler(msg):
            pass
        
        cdp.on_event(my_handler)
        assert my_handler in cdp._event_handlers
        assert len(cdp._event_handlers) == 1

    @pytest.mark.asyncio
    async def test_cdp_client_reader_dispatches_events(self):
        """_reader() calls event handlers for messages without an 'id'."""
        from qwenmesh.qwen_agent import CdpClient
        
        cdp = CdpClient(port=9222)
        
        received_events = []
        def handler(msg):
            received_events.append(msg)
        
        cdp.on_event(handler)
        
        # Simulate receiving a response (has 'id') and an event (no 'id')
        response_msg = json.dumps({"id": 1, "result": {"value": 42}})
        event_msg = json.dumps({
            "method": "Runtime.consoleAPICalled",
            "params": {"type": "log", "args": []}
        })
        
        # Use a simple dummy object instead of AsyncMock to avoid
        # AsyncMock's weird __aiter__ proxying behavior
        class WsDummy:
            async def __aiter__(self):
                yield response_msg
                yield event_msg
        
        cdp._ws = WsDummy()
        
        # Create a dummy future for the response
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        cdp._pending[1] = fut
        
        # Run the reader
        await cdp._reader()
        
        # Verify the response was handled (future resolved).
        assert fut.done()
        assert fut.result() == {"value": 42}
        
        # Verify the event was dispatched to our handler
        assert len(received_events) == 1
        assert received_events[0]["method"] == "Runtime.consoleAPICalled"


class TestMeshctlLogsCommand:
    """Test the `meshctl logs` CLI command."""

    def test_logs_command_registered(self):
        """meshctl has a 'logs' subcommand."""
        from qwenmesh.meshctl import build_parser
        parser = build_parser()
        
        # Parse a valid logs command
        args = parser.parse_args(["logs", "--tail"])
        assert args.command == "logs"
        assert args.tail is True

    def test_logs_tail_args(self):
        """meshctl logs --tail --lines 100 parses correctly."""
        from qwenmesh.meshctl import build_parser
        parser = build_parser()
        
        args = parser.parse_args(["logs", "--tail", "--lines", "100"])
        assert args.tail is True
        assert args.lines == 100

    def test_logs_clear_args(self):
        """meshctl logs --clear parses correctly."""
        from qwenmesh.meshctl import build_parser
        parser = build_parser()
        
        args = parser.parse_args(["logs", "--clear"])
        assert args.clear is True

    def test_logs_agents_filter(self):
        """meshctl logs --agents A,B,C parses correctly."""
        from qwenmesh.meshctl import build_parser
        parser = build_parser()
        
        args = parser.parse_args(["logs", "--agents", "A,B,C"])
        assert args.agents == "A,B,C"
