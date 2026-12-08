"""Persistent application settings (window geometry, hotkeys, timers)."""

import json
import os
from typing import Any, Dict

from .paths import SETTINGS_FILE, ensure_dirs

DEFAULTS: Dict[str, Any] = {
    "geometry": "1040x720",
    "pause_hotkey": "f9",
    "autosave_seconds": 20,
}


def load_settings() -> Dict[str, Any]:
    data = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
            stored = json.load(fh)
        if isinstance(stored, dict):
            data.update(stored)
    except Exception:
        pass
    return data


def save_settings(data: Dict[str, Any]) -> None:
    ensure_dirs()
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except OSError:
        pass
