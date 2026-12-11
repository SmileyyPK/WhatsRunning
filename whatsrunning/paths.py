"""Where WhatsRunning keeps its settings and its history database.

Settings:  macOS ~/Library/Application Support/WhatsRunning/settings.json
           Windows %APPDATA%\\WhatsRunning\\settings.json
History:   macOS ~/Library/Application Support/WhatsRunning/history.sqlite3
           Windows %LOCALAPPDATA%\\WhatsRunning\\history.sqlite3
Tests override both with WHATSRUNNING_CONFIG_DIR and WHATSRUNNING_DATA_DIR.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

CONFIG_ENV = "WHATSRUNNING_CONFIG_DIR"
DATA_ENV = "WHATSRUNNING_DATA_DIR"
NAME = "WhatsRunning"


def config_dir() -> Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / NAME
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / NAME
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / NAME.lower()


def data_dir() -> Path:
    override = os.environ.get(DATA_ENV)
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / NAME
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / NAME.lower()


def history_path() -> Path:
    return data_dir() / "history.sqlite3"
