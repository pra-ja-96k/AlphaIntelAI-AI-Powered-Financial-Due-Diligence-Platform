"""Compatibility shim — prefer `from settings import get_settings`."""

from settings import Settings as AppSettings
from settings import get_settings


def get_app_settings() -> AppSettings:
    return get_settings()


__all__ = ["AppSettings", "get_app_settings", "get_settings"]
