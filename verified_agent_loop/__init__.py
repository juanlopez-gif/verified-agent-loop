"""verified-agent-loop: a deterministic controller for a four-role development cycle with Claude Code.

The modules are also runnable as plain scripts (`python3 verified_agent_loop/loop.py ...`), so a
consumer can vendor an unmodified copy of this directory without installing anything.
"""
from pathlib import Path

__version__ = (Path(__file__).resolve().parent / "VERSION").read_text().strip()
