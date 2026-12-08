"""Global hotkey polling via GetAsyncKeyState.

Works system-wide without a message loop, so per-macro hotkeys and the global
pause key fire even while the app is not focused.
"""

import threading
import time
from typing import Callable, Dict, Optional, Tuple

try:
    import win32api
    import win32con

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

_MODIFIER_KEYS = {
    "ctrl": (0x11, 0xA2, 0xA3),
    "control": (0x11, 0xA2, 0xA3),
    "alt": (0x12, 0xA4, 0xA5),
    "shift": (0x10, 0xA0, 0xA1),
    "win": (0x5B, 0x5C),
}

_SPECIAL = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "pause": 0x13,
}
for _i in range(1, 25):
    _SPECIAL[f"f{_i}"] = 0x6F + _i


def parse_hotkey(spec: str) -> Optional[Tuple[Tuple[str, ...], int]]:
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        return None
    mods = []
    vk = None
    for part in parts:
        if part in _MODIFIER_KEYS:
            mods.append(part)
        elif part in _SPECIAL:
            vk = _SPECIAL[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            return None
    if vk is None:
        return None
    return tuple(mods), vk


class HotkeyManager:
    def __init__(self, callback: Callable[[str], None]):
        self.callback = callback
        self._bindings: Dict[str, Callable[[], None]] = {}
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        if not HAS_WIN32 or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="hotkeys")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def set_bindings(self, bindings: Dict[str, Callable[[], None]]) -> None:
        with self._lock:
            self._bindings = dict(bindings)

    def _modifiers_down(self, mods: Tuple[str, ...]) -> bool:
        for mod in mods:
            keys = _MODIFIER_KEYS.get(mod, ())
            if not any(win32api.GetAsyncKeyState(vk) & 0x8000 for vk in keys):
                return False
        return True

    def _loop(self) -> None:
        pressed: Dict[str, bool] = {}
        while not self._stop.is_set():
            with self._lock:
                bindings = dict(self._bindings)
            for spec, cb in bindings.items():
                parsed = parse_hotkey(spec)
                if parsed is None:
                    continue
                mods, vk = parsed
                try:
                    key_down = bool(win32api.GetAsyncKeyState(vk) & 0x8000)
                except Exception:
                    key_down = False
                active = key_down and self._modifiers_down(mods)
                if active and not pressed.get(spec, False):
                    try:
                        cb()
                    except Exception:
                        pass
                pressed[spec] = active
            time.sleep(0.04)
