"""Structured logging for Qwen Mesh v2.

Writes to both console and a rotating log file under data/logs/.
All module loggers are children of the root ``qwenmesh`` logger, which
owns the handlers; children simply propagate upward.
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime

from .config import LOGS_DIR

_ROOT_NAME = "qwenmesh"
_INITIALIZED = False


def _init_root(level: int) -> None:
    """Attach console + file handlers to the root qwenmesh logger once.

    Console output goes to STDERR. This is critical: when a module runs
    as an MCP stdio server, STDOUT is the JSON-RPC channel and any log
    line printed there corrupts the protocol.
    """
    global _INITIALIZED
    if _INITIALIZED:
        return

    root = logging.getLogger(_ROOT_NAME)
    root.setLevel(level)

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    if os.environ.get("MESH_QUIET_CONSOLE") == "1":
        pass  # file-only logging (used by long-running MCP servers)
    else:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(fmt)
        root.addHandler(console)

    stamp = datetime.now().strftime("%Y%m%d")
    file_handler = logging.FileHandler(
        LOGS_DIR / f"mesh_{stamp}.log", encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    root.propagate = False
    _INITIALIZED = True


def get_logger(name: str = "qwenmesh", level: int = logging.INFO) -> logging.Logger:
    """Return a configured logger under the qwenmesh root hierarchy."""
    _init_root(level)
    if name == _ROOT_NAME:
        return logging.getLogger(_ROOT_NAME)
    return logging.getLogger(f"{_ROOT_NAME}.{name}")


log = get_logger()
