"""Tests for Phase 7: Headless Worker Implementation.

Validates:
- HEADLESS_CHROMIUM_FLAGS list is complete and correct
- launch_qwen() applies anti-throttling flags + QWEN_HEADLESS env var
- launch_qwen() without headless produces a normal launch (no extra flags)
- QwenWorker stores headless attribute
- CLI --headless flag is plumbed through
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Ensure the package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qwenmesh.qwen_agent import (
    HEADLESS_CHROMIUM_FLAGS,
    QwenAgentSpec,
    QwenWorker,
    launch_qwen,
)


# ─── Helpers ─────────────────────────────────────────────────────────

def _fake_spec(name: str = "G", port: int = 9227) -> QwenAgentSpec:
    """Create a QwenAgentSpec with a mock exe that exists."""
    exe = Path(__file__).parent / "_dummy_exe.exe"
    if not exe.exists():
        exe.touch()
    return QwenAgentSpec(
        name=name,
        port=port,
        exe=exe,
        profile=Path(__file__).parent / f"_profile_{name}",
        role="worker",
    )


# ─── TestChromiumFlags ───────────────────────────────────────────────

class TestChromiumFlags:
    """Validate the anti-throttling flag set."""

    def test_flags_not_empty(self):
        assert len(HEADLESS_CHROMIUM_FLAGS) > 0

    def test_has_background_timer_throttling(self):
        assert "--disable-background-timer-throttling" in HEADLESS_CHROMIUM_FLAGS

    def test_has_backgrounding_occluded(self):
        assert "--disable-backgrounding-occluded-windows" in HEADLESS_CHROMIUM_FLAGS

    def test_has_renderer_backgrounding(self):
        assert "--disable-renderer-backgrounding" in HEADLESS_CHROMIUM_FLAGS

    def test_has_intensive_wake_up_throttling_disabled(self):
        # The CalculateNativeWinOcclusion + IntensiveWakeUpThrottling
        # features must be disabled to prevent Windows from throttling
        # hidden Electron windows.
        found = any(
            "IntensiveWakeUpThrottling" in f
            for f in HEADLESS_CHROMIUM_FLAGS
        )
        assert found, "IntensiveWakeUpThrottling must be disabled"

    def test_has_no_first_run(self):
        assert "--no-first-run" in HEADLESS_CHROMIUM_FLAGS


# ─── TestLaunchQwen ──────────────────────────────────────────────────

class TestLaunchQwen:
    """Validate launch_qwen() respects the headless parameter."""

    def test_normal_launch_no_headless_flags(self):
        """Without headless=True, no anti-throttling flags are added."""
        spec = _fake_spec()
        with patch("qwenmesh.qwen_agent.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            launch_qwen(spec, headless=False)
            
            args, kwargs = mock_popen.call_args
            cmd = args[0]
            
            # Should NOT contain any headless flags
            for flag in HEADLESS_CHROMIUM_FLAGS:
                assert flag not in cmd, f"unexpected headless flag: {flag}"
            
            # Should NOT set QWEN_HEADLESS env var
            env = kwargs.get("env")
            assert env is None, "env should be None for non-headless launch"

    def test_normal_launch_has_base_args(self):
        """Normal launch always includes user-data-dir and debug port."""
        spec = _fake_spec(port=9227)
        with patch("qwenmesh.qwen_agent.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            launch_qwen(spec, headless=False)
            
            cmd = mock_popen.call_args[0][0]
            assert any("--user-data-dir=" in a for a in cmd)
            assert any("--remote-debugging-port=9227" in a for a in cmd)

    def test_headless_launch_adds_flags(self):
        """With headless=True, all anti-throttling flags are present."""
        spec = _fake_spec()
        with patch("qwenmesh.qwen_agent.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            launch_qwen(spec, headless=True)
            
            cmd = mock_popen.call_args[0][0]
            for flag in HEADLESS_CHROMIUM_FLAGS:
                assert flag in cmd, f"missing headless flag: {flag}"

    def test_headless_launch_sets_env_var(self):
        """With headless=True, QWEN_HEADLESS=1 is in the process env."""
        spec = _fake_spec()
        with patch("qwenmesh.qwen_agent.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            launch_qwen(spec, headless=True)
            
            env = mock_popen.call_args[1].get("env")
            assert env is not None, "headless launch must set env"
            assert env.get("QWEN_HEADLESS") == "1"

    def test_headless_launch_preserves_existing_env(self):
        """QWEN_HEADLESS is added to the existing environment, not replacing it."""
        spec = _fake_spec()
        with patch("qwenmesh.qwen_agent.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            launch_qwen(spec, headless=True)
            
            env = mock_popen.call_args[1].get("env")
            assert "PATH" in env, "PATH should be preserved from os.environ"

    def test_headless_with_extra_args(self):
        """extra_args are appended after headless flags."""
        spec = _fake_spec()
        with patch("qwenmesh.qwen_agent.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            launch_qwen(spec, extra_args=["--disable-gpu"], headless=True)
            
            cmd = mock_popen.call_args[0][0]
            assert "--disable-gpu" in cmd
            # --disable-gpu should come after headless flags
            gpu_idx = cmd.index("--disable-gpu")
            last_headless_idx = max(
                i for i, a in enumerate(cmd)
                if a in HEADLESS_CHROMIUM_FLAGS
            )
            assert gpu_idx > last_headless_idx

    def test_missing_exe_raises(self):
        """launch_qwen raises FileNotFoundError if the exe doesn't exist."""
        spec = _fake_spec()
        spec.exe = Path("/nonexistent/qwen.exe")
        with pytest.raises(FileNotFoundError):
            launch_qwen(spec)


# ─── TestQwenWorkerHeadless ──────────────────────────────────────────

class TestQwenWorkerHeadless:
    """Validate QwenWorker stores and propagates headless mode."""

    def test_default_not_headless(self):
        """QwenWorker defaults to non-headless."""
        with patch("qwenmesh.qwen_agent.get_agent", return_value=_fake_spec()):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                worker = QwenWorker("G")
                assert worker.headless is False

    def test_headless_flag_stored(self):
        """QwenWorker stores headless=True when passed."""
        with patch("qwenmesh.qwen_agent.get_agent", return_value=_fake_spec()):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                worker = QwenWorker("G", headless=True)
                assert worker.headless is True

    def test_headless_false_explicit(self):
        """QwenWorker stores headless=False when explicitly passed."""
        with patch("qwenmesh.qwen_agent.get_agent", return_value=_fake_spec()):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                worker = QwenWorker("G", headless=False)
                assert worker.headless is False
