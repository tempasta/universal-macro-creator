"""Screen capture and image matching helpers.

Includes DPI awareness, a shared capture cache/thread (P2), grayscale plus
coarse-to-fine template matching (P3) and an OpenCV thread cap (P9).
"""

import ctypes
import os
import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
import pygetwindow as gw
from PIL import ImageGrab

try:
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32ui

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

# P9: keep OpenCV from spawning a thread per core for every match.
try:
    cv2.setNumThreads(2)
except Exception:
    pass


def set_dpi_awareness() -> None:
    """P5: make Tk and screen coordinates agree on high-DPI displays."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_TEMPLATE_CACHE: Dict[str, Tuple[float, np.ndarray]] = {}
_TEMPLATE_LOCK = threading.Lock()

# Global matching options (updated from the app's Settings dialog).
MATCH_OPTIONS: Dict[str, bool] = {"grayscale": True}


def set_match_options(grayscale: bool = True) -> None:
    MATCH_OPTIONS["grayscale"] = bool(grayscale)
    with _TEMPLATE_LOCK:
        _TEMPLATE_CACHE.clear()


def scale_factors(
    saved_size: Optional[Tuple[int, int]], current_size: Optional[Tuple[int, int]]
) -> Tuple[float, float]:
    """Return x/y scale factors between the authored and current window size."""
    if not saved_size or not current_size:
        return 1.0, 1.0
    try:
        sw, sh = int(saved_size[0]), int(saved_size[1])
        cw, ch = int(current_size[0]), int(current_size[1])
    except (TypeError, ValueError, IndexError):
        return 1.0, 1.0
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        return 1.0, 1.0
    return cw / sw, ch / sh


def aspect_ratio_matches(
    saved_size: Optional[Tuple[int, int]],
    current_size: Optional[Tuple[int, int]],
    tolerance: float = 0.01,
) -> bool:
    """True when two sizes share an aspect ratio (e.g. 1920x1080 vs 1280x720)."""
    if not saved_size or not current_size:
        return True
    try:
        sw, sh = float(saved_size[0]), float(saved_size[1])
        cw, ch = float(current_size[0]), float(current_size[1])
    except (TypeError, ValueError, IndexError):
        return True
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        return True
    return abs((cw / ch) - (sw / sh)) <= tolerance * max(1.0, sw / sh)


def load_template(path: str) -> Optional[np.ndarray]:
    """Load a template image, caching by path + modification time (P1)."""
    if not path:
        return None
    ap = os.path.abspath(path)
    try:
        mtime = os.path.getmtime(ap)
    except OSError:
        return None
    with _TEMPLATE_LOCK:
        cached = _TEMPLATE_CACHE.get(ap)
        if cached and cached[0] == mtime:
            return cached[1]
    img = cv2.imread(ap, cv2.IMREAD_COLOR)
    if img is None:
        return None
    with _TEMPLATE_LOCK:
        _TEMPLATE_CACHE[ap] = (mtime, img)
    return img


def match_template(
    screen_bgr: np.ndarray,
    template_bgr: np.ndarray,
    confidence: float = 0.85,
    coarse: bool = True,
    grayscale: Optional[bool] = None,
) -> Optional[Tuple[int, int, float]]:
    """Find *template_bgr* inside *screen_bgr*.

    Returns ``(x, y, score)`` in screen-relative pixels, or ``None`` when the
    best score is below *confidence*.  Uses grayscale matching (unless disabled
    in settings) with an optional half-resolution coarse pass followed by a
    full-resolution refine (P3).
    """
    if screen_bgr is None or template_bgr is None:
        return None
    th, tw = template_bgr.shape[:2]
    sh, sw = screen_bgr.shape[:2]
    if th < 1 or tw < 1 or sw < tw or sh < th:
        return None

    use_gray = MATCH_OPTIONS.get("grayscale", True) if grayscale is None else bool(grayscale)
    if use_gray:
        screen = cv2.cvtColor(screen_bgr, cv2.COLOR_BGR2GRAY)
        tpl = cv2.cvtColor(template_bgr, cv2.COLOR_BGR2GRAY)
    else:
        screen = screen_bgr
        tpl = template_bgr

    if coarse and sw * sh > 400_000:
        scale = 0.5
        small_screen = cv2.resize(
            screen,
            (max(1, int(sw * scale)), max(1, int(sh * scale))),
            interpolation=cv2.INTER_AREA,
        )
        small_tpl = cv2.resize(
            tpl,
            (max(1, int(tw * scale)), max(1, int(th * scale))),
            interpolation=cv2.INTER_AREA,
        )
        if (
            small_screen.shape[0] >= small_tpl.shape[0]
            and small_screen.shape[1] >= small_tpl.shape[1]
        ):
            res = cv2.matchTemplate(small_screen, small_tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val >= confidence - 0.12:
                cx = int(max_loc[0] / scale)
                cy = int(max_loc[1] / scale)
                pad = 10
                x0 = max(0, cx - pad)
                y0 = max(0, cy - pad)
                x1 = min(sw, cx + tw + pad)
                y1 = min(sh, cy + th + pad)
                crop = screen[y0:y1, x0:x1]
                if crop.shape[0] >= th and crop.shape[1] >= tw:
                    res2 = cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)
                    _, mv2, _, ml2 = cv2.minMaxLoc(res2)
                    if mv2 >= confidence:
                        return (x0 + ml2[0], y0 + ml2[1], float(mv2))
                return None

    res = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= confidence:
        return (int(max_loc[0]), int(max_loc[1]), float(max_val))
    return None


class ScreenCapture:
    @staticmethod
    def list_windows() -> List[str]:
        titles = []
        try:
            for t in gw.getAllTitles():
                t = t.strip()
                if t and t not in titles:
                    titles.append(t)
        except Exception:
            pass
        return ["Full Monitor"] + titles

    @staticmethod
    def window_process_name(hwnd: int) -> str:
        if not HAS_WIN32 or not hwnd:
            return ""
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = win32api.OpenProcess(0x1000, False, pid)
            try:
                path = win32process.GetModuleFileNameEx(handle, 0)
            finally:
                win32api.CloseHandle(handle)
            return os.path.basename(path)
        except Exception:
            return ""

    @staticmethod
    def list_windows_detailed() -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        if not HAS_WIN32:
            return out

        def _cb(hwnd, _extra):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            if not title:
                return True
            out.append((title, ScreenCapture.window_process_name(hwnd)))
            return True

        try:
            win32gui.EnumWindows(_cb, None)
        except Exception:
            pass
        return out

    @staticmethod
    def window_at_point(x: int, y: int) -> Optional[int]:
        if not HAS_WIN32:
            return None
        try:
            return win32gui.WindowFromPoint((int(x), int(y)))
        except Exception:
            return None

    @staticmethod
    def find_hwnd(title: str) -> Optional[int]:
        if not HAS_WIN32 or not title or title == "Full Monitor":
            return None
        if title.startswith("proc:"):
            return ScreenCapture._find_hwnd_by_process(title[5:].strip())
        hwnd = win32gui.FindWindow(None, title)
        if hwnd:
            return hwnd
        matched: List[int] = []

        def _enum_cb(h, _extra):
            if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h).strip() == title:
                matched.append(h)

        win32gui.EnumWindows(_enum_cb, None)
        return matched[0] if matched else None

    @staticmethod
    def _find_hwnd_by_process(name: str) -> Optional[int]:
        if not name:
            return None
        target = name.lower()
        found: List[int] = []

        def _enum_cb(h, _extra):
            if not win32gui.IsWindowVisible(h):
                return True
            proc = ScreenCapture.window_process_name(h).lower()
            if proc == target:
                found.append(h)
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            return None
        return found[0] if found else None

    @staticmethod
    def client_geometry(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
        """Return ``(screen_x, screen_y, client_w, client_h)`` for *hwnd*."""
        if not HAS_WIN32 or not hwnd:
            return None
        try:
            cx, cy = win32gui.ClientToScreen(hwnd, (0, 0))
            _l, _t, cw, ch = win32gui.GetClientRect(hwnd)
        except Exception:
            return None
        if cw <= 0 or ch <= 0:
            return None
        return int(cx), int(cy), int(cw), int(ch)

    @staticmethod
    def window_client_geometry(title: str) -> Optional[Tuple[int, int, int, int]]:
        hwnd = ScreenCapture.find_hwnd(title)
        if not hwnd:
            return None
        return ScreenCapture.client_geometry(hwnd)

    @staticmethod
    def capture_window_background(title: str) -> Optional[Tuple[np.ndarray, Tuple[int, int]]]:
        hwnd = ScreenCapture.find_hwnd(title)
        if not hwnd or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return None
        if win32gui.IsIconic(hwnd):
            return None

        try:
            left, top, right, bot = win32gui.GetWindowRect(hwnd)
            client = ScreenCapture.client_geometry(hwnd)
        except Exception:
            return None
        if client is None:
            return None
        client_x, client_y, client_w, client_h = client

        w = right - left
        h = bot - top
        if w <= 0 or h <= 0 or left <= -30000 or top <= -30000:
            return None

        hwnd_dc = None
        mfc_dc = None
        save_dc = None
        bitmap = None

        try:
            hwnd_dc = win32gui.GetWindowDC(hwnd)
            if not hwnd_dc:
                return None
            mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
            save_dc = mfc_dc.CreateCompatibleDC()
            bitmap = win32ui.CreateBitmap()
            bitmap.CreateCompatibleBitmap(mfc_dc, w, h)
            save_dc.SelectObject(bitmap)

            result = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
            if result == 0:
                result = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 0)

            if result == 0:
                return None

            bmpinfo = bitmap.GetInfo()
            bmpstr = bitmap.GetBitmapBits(True)
            img = np.frombuffer(bmpstr, dtype=np.uint8).reshape(
                (bmpinfo["bmHeight"], bmpinfo["bmWidth"], 4)
            )
            bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

            # Crop away the title bar / borders so coordinates are client-relative.
            ox = max(0, client_x - left)
            oy = max(0, client_y - top)
            if ox + client_w <= bgr.shape[1] and oy + client_h <= bgr.shape[0]:
                bgr = bgr[oy : oy + client_h, ox : ox + client_w]
            return bgr, (client_x, client_y)
        except Exception:
            return None
        finally:
            if bitmap is not None:
                try:
                    win32gui.DeleteObject(bitmap.GetHandle())
                except Exception:
                    pass
            if save_dc is not None:
                try:
                    save_dc.DeleteDC()
                except Exception:
                    pass
            if mfc_dc is not None:
                try:
                    mfc_dc.DeleteDC()
                except Exception:
                    pass
            if hwnd_dc:
                try:
                    win32gui.ReleaseDC(hwnd, hwnd_dc)
                except Exception:
                    pass

    @staticmethod
    def capture_target(target_window: str) -> Tuple[np.ndarray, Tuple[int, int]]:
        if target_window and target_window != "Full Monitor":
            bg = ScreenCapture.capture_window_background(target_window)
            if bg is not None:
                return bg
            hwnd = ScreenCapture.find_hwnd(target_window)
            if hwnd and HAS_WIN32:
                geo = ScreenCapture.client_geometry(hwnd)
                if geo is not None:
                    cx, cy, cw, ch = geo
                    try:
                        pil_img = ImageGrab.grab(
                            bbox=(cx, cy, cx + cw, cy + ch), all_screens=True
                        )
                        bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
                        return bgr, (cx, cy)
                    except Exception:
                        pass
            matches = [w for w in gw.getWindowsWithTitle(target_window) if w.title == target_window]
            if matches:
                win = matches[0]
                bbox = (win.left, win.top, win.left + win.width, win.top + win.height)
                pil_img = ImageGrab.grab(bbox=bbox, all_screens=True)
                bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
                return bgr, (win.left, win.top)

        pil_img = ImageGrab.grab(all_screens=True)
        bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        return bgr, (0, 0)


class CaptureCache:
    """P2: one background capture thread per target, shared by all workers."""

    def __init__(self, interval: float = 0.12):
        self.interval = interval
        self._lock = threading.Lock()
        self._frames: Dict[str, Tuple[np.ndarray, Tuple[int, int], float]] = {}
        self._threads: Dict[str, threading.Thread] = {}
        self._stops: Dict[str, threading.Event] = {}

    def get(self, target_window: str) -> Tuple[np.ndarray, Tuple[int, int]]:
        target = target_window or "Full Monitor"
        self._ensure_thread(target)
        with self._lock:
            entry = self._frames.get(target)
        if entry and time.time() - entry[2] <= max(self.interval * 3, 0.4):
            return entry[0], entry[1]
        try:
            img, origin = ScreenCapture.capture_target(target)
        except Exception:
            img, origin = np.zeros((1, 1, 3), dtype=np.uint8), (0, 0)
        with self._lock:
            self._frames[target] = (img, origin, time.time())
        return img, origin

    def _ensure_thread(self, target: str) -> None:
        with self._lock:
            thread = self._threads.get(target)
            if thread and thread.is_alive():
                return
            stop = threading.Event()
            self._stops[target] = stop
            thread = threading.Thread(
                target=self._loop, args=(target, stop), daemon=True, name=f"capture-{target[:16]}"
            )
            self._threads[target] = thread
            thread.start()

    def _loop(self, target: str, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                img, origin = ScreenCapture.capture_target(target)
                with self._lock:
                    self._frames[target] = (img, origin, time.time())
            except Exception:
                pass
            stop.wait(self.interval)

    def invalidate(self, target: Optional[str] = None) -> None:
        with self._lock:
            if target is None:
                self._frames.clear()
            else:
                self._frames.pop(target, None)

    def stop_all(self) -> None:
        with self._lock:
            stops = list(self._stops.values())
            self._stops.clear()
            self._threads.clear()
            self._frames.clear()
        for stop in stops:
            stop.set()


CAPTURE_CACHE = CaptureCache()


def find_image_on_screen(
    template_path: str,
    target_window: str = "Full Monitor",
    confidence: float = 0.85,
) -> Optional[Tuple[int, int]]:
    if not template_path or not os.path.exists(template_path):
        return None

    template = load_template(template_path)
    if template is None:
        return None

    screen_bgr, (ox, oy) = CAPTURE_CACHE.get(target_window)
    match = match_template(screen_bgr, template, confidence)
    if match is None:
        return None
    x, y, _score = match
    th, tw = template.shape[:2]
    return (ox + x + tw // 2, oy + y + th // 2)
