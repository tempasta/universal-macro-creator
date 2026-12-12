"""Low-level Windows input dispatchers (hardware and background/window messages)."""

import ctypes
from ctypes import wintypes
import os
import time
from typing import Dict, List, Optional, Tuple

try:
    import win32api
    import win32con
    import win32gui
    import win32ui
    from ctypes import windll

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


if os.name == "nt":
    ULONG_PTR = ctypes.POINTER(ctypes.c_ulong)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("_input",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_input", _INPUT_UNION),
        ]

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_ABSOLUTE = 0x8000
    MOUSEEVENTF_VIRTUALDESK = 0x4000

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_SCANCODE = 0x0008

    SWP_NOSIZE = 0x0001
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010


class HardwareInputDispatcher:
    VK_MAP: Dict[str, int] = {
        "enter": 0x0D, "return": 0x0D,
        "tab": 0x09,
        "esc": 0x1B, "escape": 0x1B,
        "space": 0x20,
        "backspace": 0x08,
        "delete": 0x2E,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
        "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12,
        "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74,
        "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
        "f11": 0x7A, "f12": 0x7B,
    }

    EXTENDED_VKS = {0x26, 0x28, 0x25, 0x27, 0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22}

    @staticmethod
    def ensure_window_focused(hwnd: Optional[int]):
        if not HAS_WIN32 or not hwnd:
            return
        try:
            if win32gui.GetForegroundWindow() != hwnd:
                if win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                win32api.keybd_event(0x12, 0, 0, 0)
                win32api.keybd_event(0x12, 0, win32con.KEYEVENTF_KEYUP, 0)
                win32gui.SetForegroundWindow(hwnd)
                time.sleep(0.06)
        except Exception:
            pass

    @staticmethod
    def _send_input(*inputs: "INPUT"):
        n = len(inputs)
        arr = (INPUT * n)(*inputs)
        ctypes.windll.user32.SendInput(n, arr, ctypes.sizeof(INPUT))

    @staticmethod
    def _to_abs_coords(x: int, y: int) -> Tuple[int, int]:
        v_left = ctypes.windll.user32.GetSystemMetrics(76)
        v_top = ctypes.windll.user32.GetSystemMetrics(77)
        v_width = ctypes.windll.user32.GetSystemMetrics(78)
        v_height = ctypes.windll.user32.GetSystemMetrics(79)

        if v_width <= 0 or v_height <= 0:
            v_left, v_top = 0, 0
            v_width = ctypes.windll.user32.GetSystemMetrics(0)
            v_height = ctypes.windll.user32.GetSystemMetrics(1)

        abs_x = int(((x - v_left) * 65535) / max(1, v_width - 1))
        abs_y = int(((y - v_top) * 65535) / max(1, v_height - 1))
        return max(0, min(65535, abs_x)), max(0, min(65535, abs_y))

    @classmethod
    def mouse_move(cls, x: int, y: int):
        ax, ay = cls._to_abs_coords(x, y)
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=ax,
                dy=ay,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=None,
            ),
        )
        cls._send_input(inp)

    @classmethod
    def mouse_down(cls, x: int, y: int, button: str = "left"):
        cls.mouse_move(x, y)
        time.sleep(0.015)
        btn = (button or "left").lower()
        flag = MOUSEEVENTF_LEFTDOWN
        if btn == "right":
            flag = MOUSEEVENTF_RIGHTDOWN
        elif btn == "middle":
            flag = MOUSEEVENTF_MIDDLEDOWN

        ax, ay = cls._to_abs_coords(x, y)
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=ax,
                dy=ay,
                mouseData=0,
                dwFlags=flag | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=None,
            ),
        )
        cls._send_input(inp)

    @classmethod
    def mouse_up(cls, x: int, y: int, button: str = "left"):
        btn = (button or "left").lower()
        flag = MOUSEEVENTF_LEFTUP
        if btn == "right":
            flag = MOUSEEVENTF_RIGHTUP
        elif btn == "middle":
            flag = MOUSEEVENTF_MIDDLEUP

        ax, ay = cls._to_abs_coords(x, y)
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=ax,
                dy=ay,
                mouseData=0,
                dwFlags=flag | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=None,
            ),
        )
        cls._send_input(inp)

    @classmethod
    def mouse_click(cls, x: int, y: int, button: str = "left", clicks: int = 1, interval: float = 0.05):
        for i in range(max(1, clicks)):
            cls.mouse_down(x, y, button=button)
            time.sleep(0.045)
            cls.mouse_up(x, y, button=button)
            if i < clicks - 1:
                time.sleep(interval)

    @classmethod
    def _resolve_vk(cls, key: str) -> Optional[int]:
        k = (key or "").strip().lower()
        if k in cls.VK_MAP:
            return cls.VK_MAP[k]
        if len(k) == 1:
            vk = ctypes.windll.user32.VkKeyScanW(ord(k))
            if vk != -1:
                return vk & 0xFF
        return None

    @classmethod
    def key_press(cls, key: str):
        vk = cls._resolve_vk(key)
        if vk is not None:
            scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
            ext_flag = KEYEVENTF_EXTENDEDKEY if vk in cls.EXTENDED_VKS else 0

            down_inp = INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(
                    wVk=vk,
                    wScan=scan,
                    dwFlags=KEYEVENTF_SCANCODE | ext_flag,
                    time=0,
                    dwExtraInfo=None,
                ),
            )
            up_inp = INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(
                    wVk=vk,
                    wScan=scan,
                    dwFlags=KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP | ext_flag,
                    time=0,
                    dwExtraInfo=None,
                ),
            )
            cls._send_input(down_inp)
            time.sleep(0.045)
            cls._send_input(up_inp)
        elif key:
            cls.key_write(key[0])

    @classmethod
    def key_write(cls, text: str, interval: float = 0.02):
        for ch in text:
            if ch == "\n":
                cls.key_press("enter")
            else:
                code = ord(ch)
                down_inp = INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=None),
                )
                up_inp = INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(
                        wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=None
                    ),
                )
                cls._send_input(down_inp)
                time.sleep(0.02)
                cls._send_input(up_inp)
            if interval > 0:
                time.sleep(interval)


class BackgroundInputDispatcher:
    VK_MAP: Dict[str, int] = {
        "enter": win32con.VK_RETURN if HAS_WIN32 else 0x0D,
        "return": win32con.VK_RETURN if HAS_WIN32 else 0x0D,
        "tab": win32con.VK_TAB if HAS_WIN32 else 0x09,
        "esc": win32con.VK_ESCAPE if HAS_WIN32 else 0x1B,
        "escape": win32con.VK_ESCAPE if HAS_WIN32 else 0x1B,
        "space": win32con.VK_SPACE if HAS_WIN32 else 0x20,
        "backspace": win32con.VK_BACK if HAS_WIN32 else 0x08,
        "delete": win32con.VK_DELETE if HAS_WIN32 else 0x2E,
        "up": win32con.VK_UP if HAS_WIN32 else 0x26,
        "down": win32con.VK_DOWN if HAS_WIN32 else 0x28,
        "left": win32con.VK_LEFT if HAS_WIN32 else 0x25,
        "right": win32con.VK_RIGHT if HAS_WIN32 else 0x27,
        "shift": win32con.VK_SHIFT if HAS_WIN32 else 0x10,
        "ctrl": win32con.VK_CONTROL if HAS_WIN32 else 0x11,
        "control": win32con.VK_CONTROL if HAS_WIN32 else 0x11,
        "alt": win32con.VK_MENU if HAS_WIN32 else 0x12,
        "f1": win32con.VK_F1 if HAS_WIN32 else 0x70,
        "f2": win32con.VK_F2 if HAS_WIN32 else 0x71,
        "f3": win32con.VK_F3 if HAS_WIN32 else 0x72,
        "f4": win32con.VK_F4 if HAS_WIN32 else 0x73,
        "f5": win32con.VK_F5 if HAS_WIN32 else 0x74,
    }

    _saved_cursor = None

    @staticmethod
    def _resolve_target_hwnd(hwnd: int, use_child: bool = False) -> int:
        if not HAS_WIN32 or not use_child:
            return hwnd
        children: List[int] = []

        def _enum_child(ch, _extra):
            if win32gui.IsWindowVisible(ch):
                cls_name = win32gui.GetClassName(ch)
                if "Unity" in cls_name or "Chrome" in cls_name or "Render" in cls_name:
                    children.insert(0, ch)
                else:
                    children.append(ch)
            return True

        try:
            win32gui.EnumChildWindows(hwnd, _enum_child, None)
        except Exception:
            pass
        return children[0] if children else hwnd

    @staticmethod
    def _spoof_activate(hwnd: int):
        if not HAS_WIN32:
            return
        try:
            win32gui.SendMessage(hwnd, win32con.WM_ACTIVATE, win32con.WA_ACTIVE, 0)
            win32gui.SendMessage(hwnd, win32con.WM_SETFOCUS, 0, 0)
        except Exception:
            pass

    @staticmethod
    def _to_client_xy(hwnd: int, x: int, y: int) -> Tuple[int, int]:
        cx, cy = win32gui.ScreenToClient(hwnd, (int(x), int(y)))
        return cx, cy

    @staticmethod
    def _pack_signed_lparam(x: int, y: int) -> int:
        return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)

    @staticmethod
    def _button_msgs(button: str) -> Tuple[int, int, int]:
        btn = (button or "left").lower()
        if btn == "right":
            return win32con.WM_RBUTTONDOWN, win32con.WM_RBUTTONUP, win32con.MK_RBUTTON
        if btn == "middle":
            return win32con.WM_MBUTTONDOWN, win32con.WM_MBUTTONUP, win32con.MK_MBUTTON
        return win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.MK_LBUTTON

    @classmethod
    def mouse_move(cls, hwnd: int, x: int, y: int, sync: bool = False, spoof_active: bool = False, use_child: bool = False):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        if spoof_active:
            cls._spoof_activate(target)
        cx, cy = cls._to_client_xy(target, x, y)
        lparam = cls._pack_signed_lparam(cx, cy)
        screen_lparam = cls._pack_signed_lparam(x, y)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        if spoof_active:
            win32gui.SendMessage(target, win32con.WM_NCHITTEST, 0, screen_lparam)
            win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, win32con.WM_MOUSEMOVE))
        fn(target, win32con.WM_MOUSEMOVE, 0, lparam)

    @classmethod
    def mouse_down(cls, hwnd: int, x: int, y: int, button: str = "left", sync: bool = False, spoof_active: bool = False, use_child: bool = False):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        if spoof_active:
            cls._spoof_activate(target)
            cls._saved_cursor = None
            try:
                cls._saved_cursor = win32api.GetCursorPos()
                win32api.SetCursorPos((int(x), int(y)))
                time.sleep(0.05)
            except Exception:
                pass
        cx, cy = cls._to_client_xy(target, x, y)
        lparam = cls._pack_signed_lparam(cx, cy)
        screen_lparam = cls._pack_signed_lparam(x, y)
        down_msg, _, mk_flag = cls._button_msgs(button)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        if spoof_active:
            win32gui.SendMessage(target, win32con.WM_NCHITTEST, 0, screen_lparam)
            win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, down_msg))
            win32gui.SendMessage(target, win32con.WM_MOUSEACTIVATE, hwnd, win32api.MAKELONG(1, down_msg))
        fn(target, down_msg, mk_flag, lparam)

    @classmethod
    def mouse_up(cls, hwnd: int, x: int, y: int, button: str = "left", sync: bool = False, spoof_active: bool = False, use_child: bool = False):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        cx, cy = cls._to_client_xy(target, x, y)
        lparam = cls._pack_signed_lparam(cx, cy)
        _, up_msg, _ = cls._button_msgs(button)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        fn(target, up_msg, 0, lparam)
        if spoof_active:
            if cls._saved_cursor is not None:
                try:
                    win32api.SetCursorPos(cls._saved_cursor)
                except Exception:
                    pass
                cls._saved_cursor = None

    @classmethod
    def mouse_click(cls, hwnd: int, x: int, y: int, button: str = "left", clicks: int = 1, interval: float = 0.05, sync: bool = False, spoof_active: bool = False, use_child: bool = False):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        if spoof_active:
            cls._spoof_activate(target)
        cx, cy = cls._to_client_xy(target, x, y)
        lparam = cls._pack_signed_lparam(cx, cy)
        screen_lparam = cls._pack_signed_lparam(x, y)
        down_msg, up_msg, mk_flag = cls._button_msgs(button)
        fn = win32gui.SendMessage if sync else win32api.PostMessage

        saved_cursor = None
        if spoof_active and HAS_WIN32:
            try:
                saved_cursor = win32api.GetCursorPos()
                win32api.SetCursorPos((int(x), int(y)))
                # Unity reads the pointer on its next Update, so give it a frame
                # at the target before clicking; no cursor clipping here.
                time.sleep(0.05)
            except Exception:
                saved_cursor = None

        try:
            for i in range(max(1, clicks)):
                if spoof_active:
                    win32gui.SendMessage(target, win32con.WM_NCHITTEST, 0, screen_lparam)
                    win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, win32con.WM_MOUSEMOVE))
                fn(target, win32con.WM_MOUSEMOVE, 0, lparam)
                if spoof_active:
                    win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, down_msg))
                    win32gui.SendMessage(target, win32con.WM_MOUSEACTIVATE, hwnd, win32api.MAKELONG(1, down_msg))
                fn(target, down_msg, mk_flag, lparam)
                time.sleep(0.045)
                fn(target, up_msg, 0, lparam)
                if i < clicks - 1:
                    time.sleep(interval)
        finally:
            if saved_cursor is not None:
                try:
                    win32api.SetCursorPos(saved_cursor)
                except Exception:
                    pass

    # ------------------------------------------------------------ shift window
    @staticmethod
    def shift_window_for_client_point(hwnd: int, rx: int, ry: int) -> None:
        """Move *hwnd* so its client point (rx, ry) sits under the real cursor.

        Used by the ``shift_window_activate`` input method: the cursor never
        moves, so there is no save/move/restore dance.
        """
        if not HAS_WIN32 or not hwnd:
            return
        try:
            ox, oy = win32gui.ClientToScreen(hwnd, (0, 0))
            cx, cy = win32api.GetCursorPos()
            dx = int(cx - (ox + rx))
            dy = int(cy - (oy + ry))
            if dx == 0 and dy == 0:
                return
            left, top, _right, _bot = win32gui.GetWindowRect(hwnd)
            win32gui.SetWindowPos(
                hwnd, 0, left + dx, top + dy, 0, 0,
                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
            )
        except Exception:
            pass

    @classmethod
    def _window_mouse_msg(cls, target: int, msg: int, rx: int, ry: int, wparam: int = 0, sync: bool = True):
        lparam = cls._pack_signed_lparam(rx, ry)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        fn(target, msg, wparam, lparam)

    @staticmethod
    def restore_window_position(hwnd: int, rect) -> None:
        """Restore a window rect captured before ``shift_window_activate`` moved it."""
        if not HAS_WIN32 or not hwnd or not rect:
            return
        try:
            left, top, right, bot = rect
            win32gui.SetWindowPos(
                hwnd, 0, int(left), int(top), int(right - left), int(bot - top),
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        except Exception:
            pass

    @classmethod
    def _shift_target(
        cls, hwnd: int, rx: int, ry: int, use_child: bool
    ) -> Tuple[int, int, int]:
        """Resolve the message target, activate it and move the window.

        Returns ``(target, screen_x, screen_y)`` where the screen coordinates
        are computed *after* the window has been moved.
        """
        target = cls._resolve_target_hwnd(hwnd, use_child)
        cls._spoof_activate(target)
        # Move the top-level window so (rx, ry) sits under the real cursor.
        cls.shift_window_for_client_point(hwnd, rx, ry)
        try:
            sx, sy = win32gui.ClientToScreen(target, (int(rx), int(ry)))
        except Exception:
            sx, sy = int(rx), int(ry)
        return target, int(sx), int(sy)

    @classmethod
    def _window_click_messages(
        cls, target: int, hwnd: int, sx: int, sy: int, rx: int, ry: int,
        down_msg: int, mk_flag: int, sync: bool,
    ):
        screen_lparam = cls._pack_signed_lparam(sx, sy)
        lparam = cls._pack_signed_lparam(rx, ry)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        win32gui.SendMessage(target, win32con.WM_NCHITTEST, 0, screen_lparam)
        win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, win32con.WM_MOUSEMOVE))
        fn(target, win32con.WM_MOUSEMOVE, 0, lparam)
        win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, down_msg))
        win32gui.SendMessage(target, win32con.WM_MOUSEACTIVATE, hwnd, win32api.MAKELONG(1, down_msg))
        fn(target, down_msg, mk_flag, lparam)

    @classmethod
    def mouse_move_window(cls, hwnd: int, rx: int, ry: int, sync: bool = True, use_child: bool = True):
        target, sx, sy = cls._shift_target(hwnd, rx, ry, use_child)
        screen_lparam = cls._pack_signed_lparam(sx, sy)
        lparam = cls._pack_signed_lparam(rx, ry)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        win32gui.SendMessage(target, win32con.WM_NCHITTEST, 0, screen_lparam)
        win32gui.SendMessage(target, win32con.WM_SETCURSOR, target, win32api.MAKELONG(1, win32con.WM_MOUSEMOVE))
        fn(target, win32con.WM_MOUSEMOVE, 0, lparam)

    @classmethod
    def mouse_down_window(cls, hwnd: int, rx: int, ry: int, button: str = "left", sync: bool = True, use_child: bool = True):
        target, sx, sy = cls._shift_target(hwnd, rx, ry, use_child)
        time.sleep(0.05)
        down_msg, _, mk_flag = cls._button_msgs(button)
        cls._window_click_messages(target, hwnd, sx, sy, rx, ry, down_msg, mk_flag, sync)

    @classmethod
    def mouse_up_window(cls, hwnd: int, rx: int, ry: int, button: str = "left", sync: bool = True, use_child: bool = True):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        _, up_msg, _ = cls._button_msgs(button)
        cls._window_mouse_msg(target, up_msg, rx, ry, 0, sync)

    @classmethod
    def mouse_click_window(
        cls, hwnd: int, rx: int, ry: int, button: str = "left",
        clicks: int = 1, interval: float = 0.05, sync: bool = True,
        use_child: bool = True,
    ):
        target, sx, sy = cls._shift_target(hwnd, rx, ry, use_child)
        down_msg, up_msg, mk_flag = cls._button_msgs(button)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        lparam = cls._pack_signed_lparam(rx, ry)
        # Give the target a frame to observe its new position / the cursor.
        time.sleep(0.06)
        for i in range(max(1, clicks)):
            cls._window_click_messages(target, hwnd, sx, sy, rx, ry, down_msg, mk_flag, sync)
            time.sleep(0.045)
            fn(target, up_msg, 0, lparam)
            if i < clicks - 1:
                time.sleep(interval)

    @classmethod
    def _resolve_vk(cls, key: str) -> Optional[int]:
        k = (key or "").strip().lower()
        if k in cls.VK_MAP:
            return cls.VK_MAP[k]
        if len(k) == 1:
            vk = ctypes.windll.user32.VkKeyScanW(ord(k))
            if vk != -1:
                return vk & 0xFF
        return None

    @classmethod
    def key_press(cls, hwnd: int, key: str, sync: bool = False, spoof_active: bool = False, use_child: bool = False):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        if spoof_active:
            cls._spoof_activate(target)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        vk = cls._resolve_vk(key)
        if vk is not None:
            scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
            lparam_down = 1 | (scan << 16)
            lparam_up = 1 | (scan << 16) | (1 << 30) | (1 << 31)
            fn(target, win32con.WM_KEYDOWN, vk, lparam_down)
            time.sleep(0.045)
            fn(target, win32con.WM_KEYUP, vk, lparam_up)
        elif key:
            fn(target, win32con.WM_CHAR, ord(key[0]), 1)

    @classmethod
    def key_write(cls, hwnd: int, text: str, interval: float = 0.02, sync: bool = False, spoof_active: bool = False, use_child: bool = False):
        target = cls._resolve_target_hwnd(hwnd, use_child)
        if spoof_active:
            cls._spoof_activate(target)
        fn = win32gui.SendMessage if sync else win32api.PostMessage
        for ch in text:
            if ch == "\n":
                cls.key_press(target, "enter", sync=sync, spoof_active=False, use_child=False)
            else:
                fn(target, win32con.WM_CHAR, ord(ch), 1)
            if interval > 0:
                time.sleep(interval)
