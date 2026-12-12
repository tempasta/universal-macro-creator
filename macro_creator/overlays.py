"""Tk overlays: region snipper, point picker and scan visualizer."""

import ctypes
import os
import time
import tkinter as tk
from typing import List, Optional, Tuple

from PIL import ImageGrab

from .capture import ScreenCapture, scale_factors
from .models import Macro
from .paths import ASSETS_DIR

try:
    import win32con
    import win32gui

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


class RegionSelector:
    def __init__(self, parent: tk.Tk):
        self.parent = parent
        self.selected_rect: Optional[Tuple[int, int, int, int]] = None
        self.saved_path: Optional[str] = None
        self.start_x = 0
        self.start_y = 0
        self.rect_id = None

    def snip(self, save_prefix: str = "tpl", save_dir: Optional[str] = None):
        save_dir = save_dir or ASSETS_DIR
        os.makedirs(save_dir, exist_ok=True)

        self.parent.withdraw()
        time.sleep(0.15)

        full_pil = ImageGrab.grab(all_screens=True)
        w, h = full_pil.size

        win = tk.Toplevel()
        win.overrideredirect(True)
        win.geometry(f"{w}x{h}+0+0")
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.35)
        win.configure(bg="black")

        canvas = tk.Canvas(win, width=w, height=h, highlightthickness=0, cursor="cross")
        canvas.pack(fill=tk.BOTH, expand=True)

        def on_press(event):
            self.start_x, self.start_y = event.x_root, event.y_root
            if self.rect_id:
                canvas.delete(self.rect_id)
            self.rect_id = canvas.create_rectangle(
                event.x, event.y, event.x, event.y, outline="#00FF88", width=2
            )

        def on_drag(event):
            if self.rect_id:
                x0 = self.start_x - win.winfo_rootx()
                y0 = self.start_y - win.winfo_rooty()
                canvas.coords(self.rect_id, x0, y0, event.x, event.y)

        def on_release(event):
            x1, y1 = self.start_x, self.start_y
            x2, y2 = event.x_root, event.y_root
            rx, ry = min(x1, x2), min(y1, y2)
            rw, rh = abs(x2 - x1), abs(y2 - y1)
            win.destroy()

            if rw >= 5 and rh >= 5:
                cropped = full_pil.crop((rx, ry, rx + rw, ry + rh))
                fname = f"{save_prefix}_{int(time.time() * 1000)}.png"
                fpath = os.path.join(save_dir, fname)
                cropped.save(fpath)
                self.selected_rect = (rx, ry, rw, rh)
                self.saved_path = fpath

        def on_escape(_event):
            win.destroy()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        win.bind("<Escape>", on_escape)

        win.wait_window()
        self.parent.deiconify()

        if self.selected_rect and self.saved_path:
            return self.selected_rect, self.saved_path
        return None


class PointPicker:
    def __init__(self, parent: tk.Misc):
        self.parent = parent
        self.picked_xy: Optional[Tuple[int, int]] = None

    def pick(self) -> Optional[Tuple[int, int]]:
        self.picked_xy = None
        root = self.parent._root()

        try:
            self.parent.grab_release()
        except Exception:
            pass

        parent_was_open = (
            self.parent is not root
            and self.parent.winfo_exists()
            and self.parent.state() != "withdrawn"
        )
        if parent_was_open:
            try:
                self.parent.withdraw()
            except Exception:
                pass
        root.withdraw()
        root.update_idletasks()
        time.sleep(0.15)

        if os.name == "nt":
            v_left = ctypes.windll.user32.GetSystemMetrics(76)
            v_top = ctypes.windll.user32.GetSystemMetrics(77)
            v_width = ctypes.windll.user32.GetSystemMetrics(78)
            v_height = ctypes.windll.user32.GetSystemMetrics(79)
        else:
            v_left, v_top = 0, 0
            v_width = root.winfo_screenwidth()
            v_height = root.winfo_screenheight()

        win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.geometry(f"{v_width}x{v_height}+{v_left}+{v_top}")
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.30)
        win.configure(bg="black")

        canvas = tk.Canvas(
            win, width=v_width, height=v_height, highlightthickness=0, cursor="crosshair", bg="black"
        )
        canvas.pack(fill=tk.BOTH, expand=True)

        hline = canvas.create_line(0, 0, v_width, 0, fill="#00FF88", width=1)
        vline = canvas.create_line(0, 0, 0, v_height, fill="#00FF88", width=1)
        coord_lbl = canvas.create_text(
            20, 20, anchor="nw", fill="#00FF88", font=("Segoe UI", 12, "bold"),
            text="Click anywhere to pick position (ESC to cancel)"
        )

        def close_picker(_event=None):
            if win.winfo_exists():
                try:
                    win.grab_release()
                except Exception:
                    pass
                win.destroy()

        def on_move(event):
            cx = event.x_root - v_left
            cy = event.y_root - v_top
            canvas.coords(hline, 0, cy, v_width, cy)
            canvas.coords(vline, cx, 0, cx, v_height)
            canvas.itemconfigure(coord_lbl, text=f"({event.x_root}, {event.y_root})  [ESC to cancel]")

        def on_click(event):
            self.picked_xy = (int(event.x_root), int(event.y_root))
            close_picker()

        canvas.bind("<Motion>", on_move)
        canvas.bind("<ButtonPress-1>", on_click)
        canvas.bind("<Escape>", close_picker)
        win.bind("<Escape>", close_picker)
        win.bind_all("<Escape>", close_picker)

        win.update_idletasks()
        win.focus_force()
        win.grab_set()
        win.wait_window()

        try:
            win.unbind_all("<Escape>")
        except Exception:
            pass

        if root.winfo_exists():
            root.deiconify()
        if parent_was_open and self.parent.winfo_exists():
            self.parent.deiconify()
            self.parent.lift()
            self.parent.focus_force()

        return self.picked_xy


class ScanVisualizerOverlay:
    COLORS = ["#00FF88", "#38BDF8", "#FACC15", "#F472B6", "#A78BFA", "#FB923C"]

    def __init__(self, root: tk.Tk, get_macros_fn, get_state_fn, get_cooldown_fn):
        self.root = root
        self.get_macros = get_macros_fn
        self.get_state = get_state_fn
        self.get_cooldown = get_cooldown_fn
        self.win: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None
        self.visible = False
        self._origin = (0, 0)
        self._after_id: Optional[str] = None

    def toggle(self) -> bool:
        if self.visible:
            self.hide()
        else:
            self.show()
        return self.visible

    def show(self):
        if self.visible:
            return
        self.visible = True

        if os.name == "nt":
            v_left = ctypes.windll.user32.GetSystemMetrics(76)
            v_top = ctypes.windll.user32.GetSystemMetrics(77)
            v_width = ctypes.windll.user32.GetSystemMetrics(78)
            v_height = ctypes.windll.user32.GetSystemMetrics(79)
        else:
            v_left, v_top = 0, 0
            v_width = self.root.winfo_screenwidth()
            v_height = self.root.winfo_screenheight()

        self._origin = (v_left, v_top)
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.geometry(f"{v_width}x{v_height}+{v_left}+{v_top}")
        self.win.attributes("-topmost", True)

        transparent_bg = "#010203"
        self.win.configure(bg=transparent_bg)
        try:
            self.win.wm_attributes("-transparentcolor", transparent_bg)
        except Exception:
            self.win.attributes("-alpha", 0.35)

        if HAS_WIN32:
            self.win.update_idletasks()
            try:
                hwnd = win32gui.GetParent(self.win.winfo_id()) or self.win.winfo_id()
                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                win32gui.SetWindowLong(
                    hwnd,
                    win32con.GWL_EXSTYLE,
                    ex_style | win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOOLWINDOW,
                )
            except Exception:
                pass

        self.canvas = tk.Canvas(self.win, width=v_width, height=v_height, bg=transparent_bg, highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self._refresh_loop()

    def hide(self):
        self.visible = False
        if self._after_id:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self.win:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
            self.canvas = None

    def _get_macro_scan_box(self, m: Macro) -> Optional[Tuple[int, int, int, int, str]]:
        trig = m.trigger
        if trig.mode == "delay":
            return None

        # Whole-screen scans are intentionally not drawn on the overlay.
        if trig.scan_whole_screen:
            return None

        targeted = trig.target_window and trig.target_window != "Full Monitor"
        geo = ScreenCapture.window_client_geometry(trig.target_window) if targeted else None

        if trig.region:
            rx, ry, rw, rh = trig.region
            detail = (
                f"img({os.path.basename(trig.template_path)})"
                if trig.mode == "image"
                else f"text('{trig.target_text}')"
            )
            if targeted:
                if geo is None:
                    return None
                # Region coordinates are relative to the target window's client
                # area, so translate (and scale) them onto the screen.
                sx, sy = scale_factors(
                    trig.window_size, (int(geo[2]), int(geo[3]))
                )
                return (
                    int(geo[0] + rx * sx),
                    int(geo[1] + ry * sy),
                    max(1, int(rw * sx)),
                    max(1, int(rh * sy)),
                    detail,
                )
            return (rx, ry, rw, rh, detail)

        if targeted:
            if geo is not None:
                detail = f"Full Window: {trig.mode}"
                return (int(geo[0]), int(geo[1]), int(geo[2]), int(geo[3]), detail)
            if HAS_WIN32:
                hwnd = ScreenCapture.find_hwnd(trig.target_window)
                if hwnd:
                    left, top, right, bot = win32gui.GetWindowRect(hwnd)
                    detail = f"Full Window: {trig.mode}"
                    return (left, top, max(10, right - left), max(10, bot - top), detail)

        return None

    def _refresh_loop(self):
        if not self.visible or not self.canvas or not self.win:
            return
        # Keep the transparent overlay above ordinary / game windows.
        try:
            self.win.attributes("-topmost", True)
            self.win.lift()
        except Exception:
            pass
        self.canvas.delete("all")
        ox, oy = self._origin

        macros: List[Macro] = self.get_macros()
        for idx, m in enumerate(macros):
            box = self._get_macro_scan_box(m)
            if not box:
                continue
            rx, ry, rw, rh, detail = box
            x0, y0 = rx - ox, ry - oy
            x1, y1 = x0 + rw, y0 + rh

            state = self.get_state(m.name)
            cd = self.get_cooldown(m.name)

            if state == "RUN":
                color = "#00FF88"
                dash = ()
                width = 3
                status_badge = "RUN"
            elif state == "CD":
                color = "#FACC15"
                dash = (4, 3)
                width = 2
                status_badge = f"CD ({cd:.1f}s)"
            elif state == "ON":
                color = self.COLORS[idx % len(self.COLORS)]
                dash = ()
                width = 2
                status_badge = "ON"
            else:
                color = "#94A3B8"
                dash = (6, 4)
                width = 2
                status_badge = "OFF"

            self.canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=width, dash=dash)

            label = f"[{status_badge}] {m.name} • {detail}"
            lbl_y = max(4, y0 - 20)
            self.canvas.create_rectangle(
                x0, lbl_y, x0 + len(label) * 7 + 14, lbl_y + 18, fill="#0F172A", outline=color, width=1
            )
            self.canvas.create_text(
                x0 + 6, lbl_y + 9, text=label, anchor="w", fill=color, font=("Segoe UI", 9, "bold")
            )

        self._after_id = self.root.after(150, self._refresh_loop)
