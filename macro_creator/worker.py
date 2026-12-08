"""Macro execution worker and runner manager."""

import os
import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
import pyautogui
import pytesseract

try:
    import win32api
    import win32gui

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

from .capture import ScreenCapture, find_image_on_screen
from .input_dispatchers import BackgroundInputDispatcher, HardwareInputDispatcher
from .models import Action, Macro, MacroTrigger
from .paths import abs_path

pyautogui.FAILSAFE = True


class MacroWorker:
    def __init__(self, macro: Macro, log_callback, on_state_change):
        self.macro = macro
        self.log = log_callback
        self.on_state_change = on_state_change
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state_lock = threading.Lock()
        self._running_actions: bool = False
        self.cooldown_until: float = 0.0

    @property
    def is_enabled(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    @property
    def is_running_actions(self) -> bool:
        with self._state_lock:
            return self.is_enabled and self._running_actions

    @property
    def cooldown_remaining(self) -> float:
        if not self.is_enabled:
            return 0.0
        return max(0.0, self.cooldown_until - time.time())

    @property
    def is_on_cooldown(self) -> bool:
        return self.cooldown_remaining > 0.0

    def get_state_code(self) -> str:
        if not self.is_enabled:
            return "OFF"
        if self.is_running_actions:
            return "RUN"
        if self.is_on_cooldown:
            return "CD"
        return "ON"

    def _set_running_actions(self, active: bool):
        with self._state_lock:
            if self._running_actions == active:
                return
            self._running_actions = active
        self.on_state_change(self.macro.name, self.get_state_code())

    def start(self):
        if self.is_enabled:
            return
        self._stop_event.clear()
        with self._state_lock:
            self._running_actions = False
        self.cooldown_until = 0.0
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self.on_state_change(self.macro.name, self.get_state_code())

    def stop(self):
        self._stop_event.set()
        with self._state_lock:
            self._running_actions = False
        self.cooldown_until = 0.0
        self.on_state_change(self.macro.name, "OFF")

    def _wait_with_stop(self, seconds: float) -> bool:
        deadline = time.time() + max(0.0, seconds)
        while time.time() < deadline:
            if self._stop_event.is_set():
                return False
            time.sleep(min(0.05, max(0.0, deadline - time.time())))
        return True

    def find_image(self, trigger: MacroTrigger) -> Optional[Tuple[int, int]]:
        template_path = abs_path(trigger.template_path)
        if not template_path or not os.path.exists(template_path):
            self.log(f"[{self.macro.name}] Image template missing on disk.")
            return None

        template = cv2.imread(template_path, cv2.IMREAD_COLOR)
        if template is None:
            return None
        th, tw = template.shape[:2]

        screen_bgr, (ox, oy) = ScreenCapture.capture_target(trigger.target_window)
        sh, sw = screen_bgr.shape[:2]

        search_img = screen_bgr
        base_x, base_y = ox, oy
        if trigger.region and not trigger.scan_whole_screen:
            rx, ry, rw, rh = trigger.region
            rel_x = max(0, rx - ox)
            rel_y = max(0, ry - oy)
            rel_w = min(rw, sw - rel_x)
            rel_h = min(rh, sh - rel_y)
            if rel_w >= tw and rel_h >= th:
                search_img = screen_bgr[rel_y : rel_y + rel_h, rel_x : rel_x + rel_w]
                base_x = ox + rel_x
                base_y = oy + rel_y

        res = cv2.matchTemplate(search_img, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val >= trigger.confidence:
            center_x = base_x + max_loc[0] + tw // 2
            center_y = base_y + max_loc[1] + th // 2
            return (center_x, center_y)
        return None

    def find_text(self, trigger: MacroTrigger) -> Optional[Tuple[int, int]]:
        target = trigger.target_text.strip().lower()
        if not target:
            return None

        screen_bgr, (ox, oy) = ScreenCapture.capture_target(trigger.target_window)
        rgb = cv2.cvtColor(screen_bgr, cv2.COLOR_BGR2RGB)
        data = pytesseract.image_to_data(rgb, output_type=pytesseract.Output.DICT)

        n = len(data["text"])
        for i in range(n):
            word = data["text"][i].strip().lower()
            if word and (target in word or word in target):
                cx = ox + data["left"][i] + data["width"][i] // 2
                cy = oy + data["top"][i] + data["height"][i] // 2
                return (cx, cy)
        return None

    def wait_for_trigger(self, trigger: MacroTrigger) -> Optional[Tuple[int, int]]:
        if trigger.mode == "delay":
            ok = self._wait_with_stop(trigger.delay_seconds)
            return (0, 0) if ok else None

        while not self._stop_event.is_set():
            if trigger.mode == "image":
                pos = self.find_image(trigger)
                if pos:
                    return pos
            elif trigger.mode == "text":
                pos = self.find_text(trigger)
                if pos:
                    return pos

            if not self._wait_with_stop(trigger.poll_interval):
                return None
        return None

    def _dispatch_action(self, act: Action, x: int, y: int, target_hwnd: Optional[int], method: str):
        p = act.params

        if method == "sendinput" and os.name == "nt":
            if target_hwnd is not None:
                HardwareInputDispatcher.ensure_window_focused(target_hwnd)

            if act.type == "mouse_move":
                HardwareInputDispatcher.mouse_move(x, y)
            elif act.type == "mouse_click":
                HardwareInputDispatcher.mouse_click(
                    x, y,
                    button=p.get("button", "left"),
                    clicks=int(p.get("clicks", 1)),
                    interval=float(p.get("interval", 0.05)),
                )
            elif act.type == "mouse_down":
                HardwareInputDispatcher.mouse_down(x, y, button=p.get("button", "left"))
            elif act.type == "mouse_up":
                HardwareInputDispatcher.mouse_up(x, y, button=p.get("button", "left"))
            elif act.type == "key_press":
                HardwareInputDispatcher.key_press(p.get("key", "enter"))
            elif act.type == "key_write":
                HardwareInputDispatcher.key_write(p.get("text", ""), interval=float(p.get("interval", 0.02)))
            return

        if method == "focus_restore_sendinput" and os.name == "nt":
            prev_hwnd = win32gui.GetForegroundWindow() if HAS_WIN32 else None
            prev_cursor = win32api.GetCursorPos() if HAS_WIN32 else None
            try:
                if target_hwnd is not None:
                    HardwareInputDispatcher.ensure_window_focused(target_hwnd)

                if act.type == "mouse_move":
                    HardwareInputDispatcher.mouse_move(x, y)
                elif act.type == "mouse_click":
                    HardwareInputDispatcher.mouse_click(
                        x, y,
                        button=p.get("button", "left"),
                        clicks=int(p.get("clicks", 1)),
                        interval=float(p.get("interval", 0.05)),
                    )
                elif act.type == "mouse_down":
                    HardwareInputDispatcher.mouse_down(x, y, button=p.get("button", "left"))
                elif act.type == "mouse_up":
                    HardwareInputDispatcher.mouse_up(x, y, button=p.get("button", "left"))
                elif act.type == "key_press":
                    HardwareInputDispatcher.key_press(p.get("key", "enter"))
                elif act.type == "key_write":
                    HardwareInputDispatcher.key_write(p.get("text", ""), interval=float(p.get("interval", 0.02)))
            finally:
                if HAS_WIN32 and prev_cursor:
                    try:
                        win32api.SetCursorPos(prev_cursor)
                    except Exception:
                        pass
                if HAS_WIN32 and prev_hwnd and prev_hwnd != target_hwnd:
                    try:
                        win32gui.SetForegroundWindow(prev_hwnd)
                    except Exception:
                        pass
            return

        if method in ("sendmessage_activate", "postmessage_child", "postmessage") and target_hwnd is not None and HAS_WIN32:
            sync = method == "sendmessage_activate"
            spoof_active = method == "sendmessage_activate"
            use_child = method in ("sendmessage_activate", "postmessage_child")

            if act.type == "mouse_move":
                BackgroundInputDispatcher.mouse_move(target_hwnd, x, y, sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "mouse_click":
                BackgroundInputDispatcher.mouse_click(
                    target_hwnd,
                    x,
                    y,
                    button=p.get("button", "left"),
                    clicks=int(p.get("clicks", 1)),
                    interval=float(p.get("interval", 0.05)),
                    sync=sync,
                    spoof_active=spoof_active,
                    use_child=use_child,
                )
            elif act.type == "mouse_down":
                BackgroundInputDispatcher.mouse_down(target_hwnd, x, y, button=p.get("button", "left"), sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "mouse_up":
                BackgroundInputDispatcher.mouse_up(target_hwnd, x, y, button=p.get("button", "left"), sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "key_press":
                BackgroundInputDispatcher.key_press(target_hwnd, p.get("key", "enter"), sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "key_write":
                BackgroundInputDispatcher.key_write(
                    target_hwnd, p.get("text", ""), interval=float(p.get("interval", 0.02)), sync=sync, spoof_active=spoof_active, use_child=use_child
                )
            return

        if act.type == "mouse_move":
            pyautogui.moveTo(x, y, duration=float(p.get("duration", 0.1)))
        elif act.type == "mouse_click":
            pyautogui.click(
                x=x,
                y=y,
                clicks=int(p.get("clicks", 1)),
                interval=float(p.get("interval", 0.05)),
                button=p.get("button", "left"),
            )
        elif act.type == "mouse_down":
            pyautogui.mouseDown(x=x, y=y, button=p.get("button", "left"))
        elif act.type == "mouse_up":
            pyautogui.mouseUp(x=x, y=y, button=p.get("button", "left"))
        elif act.type == "key_press":
            pyautogui.press(p.get("key", "enter"))
        elif act.type == "key_write":
            pyautogui.write(p.get("text", ""), interval=float(p.get("interval", 0.02)))

    def _run_loop(self):
        m = self.macro
        target_win = m.trigger.target_window
        method = m.trigger.input_method
        iteration = 0

        self.log(
            f"[{m.name}] ON (loop={'ON' if m.trigger.loop_enabled else 'OFF'}, "
            f"cooldown={m.trigger.cooldown_seconds}s, input={method})."
        )

        try:
            while not self._stop_event.is_set():
                iteration += 1
                matched_pos = self.wait_for_trigger(m.trigger)

                if self._stop_event.is_set() or matched_pos is None:
                    break

                mx, my = matched_pos
                self._set_running_actions(True)
                self.log(f"[{m.name}] RUN cycle #{iteration} ({len(m.actions)} action(s))...")

                try:
                    for idx, act in enumerate(m.actions, start=1):
                        if self._stop_event.is_set():
                            break

                        if act.type == "wait":
                            if not self._wait_with_stop(float(act.params.get("seconds", 1.0))):
                                break
                            continue

                        active_hwnd = ScreenCapture.find_hwnd(target_win) if target_win != "Full Monitor" else None
                        p = act.params
                        x = p.get("x") if p.get("x") is not None else mx
                        y = p.get("y") if p.get("y") is not None else my

                        if act.type in ("mouse_click", "mouse_move", "mouse_down", "mouse_up") and p.get("use_macro_image"):
                            found_pos = find_image_on_screen(
                                template_path=abs_path(m.trigger.template_path),
                                target_window=target_win,
                                confidence=float(p.get("scan_confidence", m.trigger.confidence)),
                            )
                            if found_pos is None:
                                self.log(f"[{m.name}]   [{idx}/{len(m.actions)}] Macro image not found on screen, skipping.")
                                continue
                            x = found_pos[0] + int(p.get("offset_x", 0))
                            y = found_pos[1] + int(p.get("offset_y", 0))

                        self.log(f"[{m.name}]   [{idx}/{len(m.actions)}] ({method}) {act.summary()}")
                        self._dispatch_action(act, int(x), int(y), active_hwnd, method)

                finally:
                    self._set_running_actions(False)

                if self._stop_event.is_set():
                    break

                cd = max(0.0, float(m.trigger.cooldown_seconds))
                if cd > 0:
                    self.cooldown_until = time.time() + cd
                    self.on_state_change(m.name, "CD")
                    self.log(f"[{m.name}] CD for {cd}s...")
                    if not self._wait_with_stop(cd):
                        break
                    self.cooldown_until = 0.0
                    self.on_state_change(m.name, "ON")

                if not m.trigger.loop_enabled or self._stop_event.is_set():
                    break

                if not self._wait_with_stop(max(0.05, m.trigger.loop_delay)):
                    break
        finally:
            self.cooldown_until = 0.0
            with self._state_lock:
                self._running_actions = False
            self._stop_event.set()
            self.log(f"[{m.name}] OFF.")
            self.on_state_change(self.macro.name, "OFF")


class MacroRunnerManager:
    def __init__(self, log_callback, on_state_change):
        self.log = log_callback
        self.on_state_change = on_state_change
        self.workers: Dict[str, MacroWorker] = {}

    def get_state(self, macro_name: str) -> str:
        w = self.workers.get(macro_name)
        return w.get_state_code() if w else "OFF"

    def is_enabled(self, macro_name: str) -> bool:
        w = self.workers.get(macro_name)
        return w.is_enabled if w else False

    def is_running_actions(self, macro_name: str) -> bool:
        w = self.workers.get(macro_name)
        return w.is_running_actions if w else False

    def cooldown_remaining(self, macro_name: str) -> float:
        w = self.workers.get(macro_name)
        return w.cooldown_remaining if w else 0.0

    def start(self, macro: Macro):
        self.stop(macro.name)
        macro_copy = Macro.from_dict(macro.to_dict())
        worker = MacroWorker(macro_copy, self.log, self.on_state_change)
        self.workers[macro.name] = worker
        worker.start()

    def stop(self, macro_name: str):
        w = self.workers.get(macro_name)
        if w:
            w.stop()

    def toggle(self, macro: Macro):
        if self.is_enabled(macro.name):
            self.stop(macro.name)
        else:
            self.start(macro)

    def start_all(self, macros: List[Macro]):
        for m in macros:
            if m.enabled:
                self.start(m)

    def stop_all(self):
        for w in list(self.workers.values()):
            w.stop()
