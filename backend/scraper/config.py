"""Compatibility shim — prefer `from settings import get_settings`."""

from settings import Settings
from settings import get_settings

__all__ = ["Settings", "get_settings"]
