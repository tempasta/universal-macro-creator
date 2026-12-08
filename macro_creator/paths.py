"""Filesystem locations and path helpers.

Runtime data (configs and captured images) lives in ``data/`` next to the
application.  This folder is intentionally git-ignored so personal profiles
and screenshots never get published.
"""

import os
import re
import sys


def _base_dir() -> str:
    # When frozen by Nuitka/PyInstaller the data should sit next to the exe.
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()
DATA_DIR = os.path.join(BASE_DIR, "data")
PROFILES_FILE = os.path.join(DATA_DIR, "profiles.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
RECOVERY_FILE = os.path.join(DATA_DIR, "recovery.json")
ASSETS_DIR = os.path.join(DATA_DIR, "assets")

# Legacy single-file layout (pre-profiles) that can be migrated automatically.
LEGACY_MACROS_FILE = os.path.join(BASE_DIR, "macros.json")
LEGACY_ASSETS_DIR = os.path.join(BASE_DIR, "macro_assets")


def ensure_dirs() -> None:
    os.makedirs(ASSETS_DIR, exist_ok=True)


def abs_path(path: str) -> str:
    """Resolve a stored (possibly relative) path to an absolute one."""
    if not path:
        return path
    if os.path.isabs(path):
        return path
    return os.path.join(BASE_DIR, path)


def rel_path(path: str) -> str:
    """Store paths relative to the app root using forward slashes."""
    if not path:
        return path
    path = os.path.abspath(path)
    try:
        return os.path.relpath(path, BASE_DIR).replace(os.sep, "/")
    except ValueError:
        return path.replace(os.sep, "/")


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("._")
    return s or "profile"


def profile_asset_dir(profile_name: str) -> str:
    return os.path.join(ASSETS_DIR, slugify(profile_name))


def sanitize_filename(name: str) -> str:
    name = os.path.basename(name or "")
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return s or "image.png"


def unique_path(directory: str, filename: str) -> str:
    """Return a free file path in *directory* based on *filename*."""
    filename = sanitize_filename(filename)
    candidate = os.path.join(directory, filename)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(filename)
    i = 1
    while True:
        candidate = os.path.join(directory, f"{stem}_{i}{ext}")
        if not os.path.exists(candidate):
            return candidate
        i += 1
