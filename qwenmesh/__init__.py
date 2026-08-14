"""Qwen Mesh v2 - Autonomous multi-agent orchestration via MCP.

A Python-native agent mesh that speaks the Model Context Protocol directly,
managing MCP servers as child processes and coordinating Python + Qwen agents
through a SQLite-backed message bus.
"""

__version__ = "2.0.0"
__all__ = [
    "config",
    "logger",
    "mcp_manager",
    "mesh_bus",
    "python_agent",
    "qwen_agent",
    "mission_controller",
    "monitor",
]
