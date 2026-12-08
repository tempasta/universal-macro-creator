"""Screen capture and image matching helpers."""

import os
from typing import List, Optional, Tuple

import cv2
import numpy as np
import pygetwindow as gw
from PIL import ImageGrab

try:
    import win32con
    import win32gui
    import win32ui
    from ctypes import windll

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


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
    def find_hwnd(title: str) -> Optional[int]:
        if not HAS_WIN32 or not title or title == "Full Monitor":
            return None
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
    def capture_window_background(title: str) -> Optional[Tuple[np.ndarray, Tuple[int, int]]]:
        hwnd = ScreenCapture.find_hwnd(title)
        if not hwnd or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return None
        if win32gui.IsIconic(hwnd):
            return None

        try:
            left, top, right, bot = win32gui.GetWindowRect(hwnd)
        except Exception:
            return None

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

            result = windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
            if result == 0:
                result = windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 0)

            if result == 0:
                return None

            bmpinfo = bitmap.GetInfo()
            bmpstr = bitmap.GetBitmapBits(True)
            img = np.frombuffer(bmpstr, dtype=np.uint8).reshape((bmpinfo["bmHeight"], bmpinfo["bmWidth"], 4))
            bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
            return bgr, (left, top)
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


def find_image_on_screen(
    template_path: str,
    target_window: str = "Full Monitor",
    confidence: float = 0.85,
) -> Optional[Tuple[int, int]]:
    if not template_path or not os.path.exists(template_path):
        return None

    template = cv2.imread(template_path, cv2.IMREAD_COLOR)
    if template is None:
        return None
    th, tw = template.shape[:2]

    screen_bgr, (ox, oy) = ScreenCapture.capture_target(target_window)
    sh, sw = screen_bgr.shape[:2]
    if sw < tw or sh < th:
        return None

    res = cv2.matchTemplate(screen_bgr, template, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= confidence:
        return (ox + max_loc[0] + tw // 2, oy + max_loc[1] + th // 2)
    return None
