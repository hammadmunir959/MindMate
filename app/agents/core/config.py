"""
app/agents/core/config.py
===========================

Compatibility re-export of the single unified Settings instance (CQ-13).
All agent/LLM configuration fields now live in app/core/config.py.
"""

from app.core.config import Settings, settings

__all__ = ["Settings", "settings"]
