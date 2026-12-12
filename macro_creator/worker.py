"""Macro execution worker and runner manager.

Implements cached templates (P1), shared frame cache (P2), per-cycle hwnd
caching (P4), throttled region OCR (P6), adaptive polling (P7), configurable
action delays and single focus per cycle (P8), plus retry/wait action upgrades
(U4), stop conditions (U14) and run-once / test-match helpers (U1).
"""

import os
import random
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import pyautogui
import pytesseract

try:
    import win32api
    import win32gui

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

from .capture import (
    CAPTURE_CACHE,
    ScreenCapture,
    find_image_on_screen,
    load_template,
    match_template,
    scale_factors,
)
from .input_dispatchers import BackgroundInputDispatcher, HardwareInputDispatcher
from .models import Action, Macro, MacroTrigger
from .paths import abs_path

pyautogui.FAILSAFE = True


def _resolve_region(
    trigger: MacroTrigger, screen_shape: Tuple[int, int]
) -> Optional[Tuple[int, int, int, int]]:
    """Resolve the macro's stored region into captured-image pixel coordinates.

    Regions are stored relative to the target window's client area when the
    macro targets a window.  If the window was resized since the macro was
    authored, coordinates are scaled proportionally.
    """
    if not trigger.region:
        return None
    try:
        rx, ry, rw, rh = (int(v) for v in trigger.region)
    except (TypeError, ValueError):
        return None
    if trigger.target_window and trigger.target_window != "Full Monitor":
        sx, sy = scale_factors(
            trigger.window_size, (int(screen_shape[1]), int(screen_shape[0]))
        )
        rx = int(rx * sx)
        ry = int(ry * sy)
        rw = max(1, int(rw * sx))
        rh = max(1, int(rh * sy))
    return rx, ry, rw, rh


def _region_view(
    trigger: MacroTrigger, screen: "cv2.Mat", origin: Tuple[int, int]
) -> Tuple["cv2.Mat", Tuple[int, int]]:
    """Return the search image and its absolute top-left origin."""
    ox, oy = origin
    if trigger.region and not trigger.scan_whole_screen:
        resolved = _resolve_region(trigger, (screen.shape[0], screen.shape[1]))
        if resolved is not None:
            rx, ry, rw, rh = resolved
            rel_x = max(0, rx)
            rel_y = max(0, ry)
            rel_w = min(rw, screen.shape[1] - rel_x)
            rel_h = min(rh, screen.shape[0] - rel_y)
            if rel_w > 0 and rel_h > 0:
                view = screen[rel_y : rel_y + rel_h, rel_x : rel_x + rel_w]
                return view, (ox + rel_x, oy + rel_y)
    return screen, origin


def _fallback_point(trigger: MacroTrigger) -> Tuple[int, int]:
    try:
        screen, (ox, oy) = CAPTURE_CACHE.get(trigger.target_window)
    except Exception:
        return (0, 0)
    resolved = _resolve_region(trigger, (screen.shape[0], screen.shape[1]))
    if resolved is not None:
        rx, ry, rw, rh = resolved
        return (ox + rx + rw // 2, oy + ry + rh // 2)
    return (ox + screen.shape[1] // 2, oy + screen.shape[0] // 2)


class MacroWorker:
    def __init__(self, macro: Macro, log_callback, on_state_change, on_run=None):
        self.macro = macro
        self.log = log_callback
        self.on_state_change = on_state_change
        self.on_run = on_run
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state_lock = threading.Lock()
        self._running_actions: bool = False
        self._paused: bool = False
        self._once: bool = False
        self._last_ocr = 0.0
        self._regex_cache: Dict[str, "re.Pattern"] = {}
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

    def start(self, once: bool = False):
        if self.is_enabled:
            if once:
                self._once = True
            return
        self._stop_event.clear()
        self._paused = False
        self._once = once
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

    def pause(self):
        self._paused = True

    def resume(self):
        self._paused = False

    def _wait_with_stop(self, seconds: float) -> bool:
        deadline = time.time() + max(0.0, seconds)
        while time.time() < deadline:
            if self._stop_event.is_set():
                return False
            time.sleep(min(0.05, max(0.0, deadline - time.time())))
        return True

    def _template(self, path: str):
        return load_template(abs_path(path)) if path else None

    def _capture(self, trigger: MacroTrigger):
        return CAPTURE_CACHE.get(trigger.target_window)

    def _view(self, trigger: MacroTrigger):
        screen, origin = self._capture(trigger)
        view, base = _region_view(trigger, screen, origin)
        return view, base

    def find_image(self, trigger: MacroTrigger) -> Optional[Tuple[int, int]]:
        paths = trigger.all_templates()
        if not paths:
            self.log(f"[{self.macro.name}] No template image configured.")
            return None
        try:
            view, base = self._view(trigger)
        except Exception as exc:
            self.log(f"[{self.macro.name}] Capture failed: {exc}")
            return None

        matches: List[Tuple[Tuple[int, int, float], Any]] = []
        for path in paths:
            template = self._template(path)
            if template is None:
                self.log(f"[{self.macro.name}] Template missing: {os.path.basename(path)}")
                matches.append((None, None))
                continue
            match = match_template(view, template, trigger.confidence)
            matches.append((match, template))

        if trigger.match_mode == "all":
            if not matches or any(m is None for m, _ in matches):
                return None
            match, template = matches[0]
        else:
            best = None
            for match, template in matches:
                if match is not None and (best is None or match[2] > best[0][2]):
                    best = (match, template)
            if best is None:
                return None
            match, template = best

        x, y, _score = match
        th, tw = template.shape[:2]
        return (base[0] + x + tw // 2, base[1] + y + th // 2)

    def _regex(self, pattern: str) -> Optional["re.Pattern"]:
        if pattern not in self._regex_cache:
            try:
                self._regex_cache[pattern] = re.compile(pattern, re.IGNORECASE)
            except re.error:
                return None
        return self._regex_cache[pattern]

    def find_text(self, trigger: MacroTrigger) -> Optional[Tuple[int, int]]:
        target = trigger.target_text.strip()
        if not target:
            return None

        now = time.time()
        throttle = max(0.4, trigger.poll_interval * 2)
        if now - self._last_ocr < throttle:
            return None
        self._last_ocr = now

        try:
            view, base = self._view(trigger)
        except Exception:
            return None

        gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
        if gray.shape[1] < 400:
            gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
            scale = 1.5
        else:
            scale = 1.0
        try:
            data = pytesseract.image_to_data(gray, output_type=pytesseract.Output.DICT)
        except Exception as exc:
            self.log(f"[{self.macro.name}] OCR failed: {exc}")
            return None

        pattern = self._regex(target) if trigger.regex else None
        if trigger.regex and pattern is None:
            self.log(f"[{self.macro.name}] Invalid regex: {target}")
            return None
        target_lower = target.lower()

        for i in range(len(data["text"])):
            word = (data["text"][i] or "").strip()
            if not word:
                continue
            if pattern is not None:
                hit = pattern.search(word) is not None
            else:
                wl = word.lower()
                hit = target_lower in wl or wl in target_lower
            if hit:
                cx = base[0] + int((data["left"][i] + data["width"][i] / 2) / scale)
                cy = base[1] + int((data["top"][i] + data["height"][i] / 2) / scale)
                return (cx, cy)
        return None

    def wait_for_trigger(self, trigger: MacroTrigger) -> Optional[Tuple[int, int]]:
        if trigger.mode == "delay":
            ok = self._wait_with_stop(trigger.delay_seconds)
            return (0, 0) if ok else None

        poll = max(0.05, trigger.poll_interval)
        max_poll = max(poll, 2.0)
        while not self._stop_event.is_set():
            if self._paused:
                if not self._wait_with_stop(0.1):
                    return None
                continue

            found = None
            if trigger.mode == "image":
                found = self.find_image(trigger)
            elif trigger.mode == "image_absent":
                if self.find_image(trigger) is None:
                    return _fallback_point(trigger)
            elif trigger.mode == "text":
                found = self.find_text(trigger)
            elif trigger.mode == "text_absent":
                if self.find_text(trigger) is None:
                    return _fallback_point(trigger)

            if found:
                return found

            if not self._wait_with_stop(poll):
                return None
            poll = min(max_poll, poll * 1.4)
        return None

    # ------------------------------------------------------------ actions
    def _locate_for_action(self, params: Dict[str, Any], target_win: str) -> Optional[Tuple[int, int]]:
        template_path = abs_path(self.macro.trigger.template_path)
        if not template_path:
            return None
        confidence = float(params.get("scan_confidence", self.macro.trigger.confidence))
        timeout = float(params.get("retry_timeout", 0.0) or 0.0)
        interval = max(0.05, float(params.get("retry_interval", 0.25) or 0.25))
        deadline = time.time() + timeout
        while True:
            pos = find_image_on_screen(template_path, target_win, confidence)
            if pos:
                return pos
            if timeout <= 0 or time.time() >= deadline or self._stop_event.is_set():
                return None
            if not self._wait_with_stop(interval):
                return None

    def _dispatch_action(
        self,
        act: Action,
        x: int,
        y: int,
        target_hwnd: Optional[int],
        method: str,
        focus: bool = True,
        origin: Tuple[int, int] = (0, 0),
    ):
        p = act.params

        if method == "shift_window_activate" and target_hwnd is not None and os.name == "nt":
            # Move the window under the real cursor, then post the messages.
            rx = int(x - origin[0])
            ry = int(y - origin[1])
            if act.type == "mouse_move":
                BackgroundInputDispatcher.mouse_move_window(target_hwnd, rx, ry, sync=True)
            elif act.type == "mouse_click":
                BackgroundInputDispatcher.mouse_click_window(
                    target_hwnd, rx, ry,
                    button=p.get("button", "left"),
                    clicks=int(p.get("clicks", 1)),
                    interval=float(p.get("interval", 0.05)),
                    sync=True,
                )
            elif act.type == "mouse_down":
                BackgroundInputDispatcher.mouse_down_window(
                    target_hwnd, rx, ry, button=p.get("button", "left"), sync=True
                )
            elif act.type == "mouse_up":
                BackgroundInputDispatcher.mouse_up_window(
                    target_hwnd, rx, ry, button=p.get("button", "left"), sync=True
                )
            elif act.type == "key_press":
                BackgroundInputDispatcher.key_press(
                    target_hwnd, p.get("key", "enter"), sync=True, spoof_active=True, use_child=True
                )
            elif act.type == "key_write":
                BackgroundInputDispatcher.key_write(
                    target_hwnd, p.get("text", ""), interval=float(p.get("interval", 0.02)),
                    sync=True, spoof_active=True, use_child=True,
                )
            return

        if method == "sendinput" and os.name == "nt":
            if focus and target_hwnd is not None:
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
                if focus and target_hwnd is not None:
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
                    target_hwnd, x, y,
                    button=p.get("button", "left"),
                    clicks=int(p.get("clicks", 1)),
                    interval=float(p.get("interval", 0.05)),
                    sync=sync, spoof_active=spoof_active, use_child=use_child,
                )
            elif act.type == "mouse_down":
                BackgroundInputDispatcher.mouse_down(target_hwnd, x, y, button=p.get("button", "left"), sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "mouse_up":
                BackgroundInputDispatcher.mouse_up(target_hwnd, x, y, button=p.get("button", "left"), sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "key_press":
                BackgroundInputDispatcher.key_press(target_hwnd, p.get("key", "enter"), sync=sync, spoof_active=spoof_active, use_child=use_child)
            elif act.type == "key_write":
                BackgroundInputDispatcher.key_write(
                    target_hwnd, p.get("text", ""), interval=float(p.get("interval", 0.02)),
                    sync=sync, spoof_active=spoof_active, use_child=use_child,
                )
            return

        if act.type == "mouse_move":
            pyautogui.moveTo(x, y, duration=float(p.get("duration", 0.1)))
        elif act.type == "mouse_click":
            pyautogui.click(x=x, y=y, clicks=int(p.get("clicks", 1)), interval=float(p.get("interval", 0.05)), button=p.get("button", "left"))
        elif act.type == "mouse_down":
            pyautogui.mouseDown(x=x, y=y, button=p.get("button", "left"))
        elif act.type == "mouse_up":
            pyautogui.mouseUp(x=x, y=y, button=p.get("button", "left"))
        elif act.type == "key_press":
            pyautogui.press(p.get("key", "enter"))
        elif act.type == "key_write":
            pyautogui.write(p.get("text", ""), interval=float(p.get("interval", 0.02)))

    def _execute_actions(self, matched_pos: Tuple[int, int], target_win: str, method: str):
        m = self.macro
        hwnd = ScreenCapture.find_hwnd(target_win) if target_win != "Full Monitor" else None
        # P8: focus the target once per cycle for hardware input.
        if method == "sendinput" and hwnd:
            HardwareInputDispatcher.ensure_window_focused(hwnd)
        focus_each = method not in ("sendinput", "shift_window_activate")
        mx, my = matched_pos

        # Window-relative action coordinates: convert stored coordinates into
        # screen space using the live capture origin, scaling if the window
        # size changed since the macro was authored.
        origin = (0, 0)
        scale = (1.0, 1.0)
        if target_win != "Full Monitor":
            try:
                screen, origin = self._capture(m.trigger)
                scale = scale_factors(
                    m.trigger.window_size, (screen.shape[1], screen.shape[0])
                )
            except Exception:
                origin, scale = (0, 0), (1.0, 1.0)

        def to_screen(vx, vy):
            return int(origin[0] + vx * scale[0]), int(origin[1] + vy * scale[1])

        saved_rect = None
        if method == "shift_window_activate" and hwnd and HAS_WIN32:
            try:
                saved_rect = win32gui.GetWindowRect(hwnd)
            except Exception:
                saved_rect = None

        try:
            for idx, act in enumerate(m.actions, start=1):
                if self._stop_event.is_set():
                    break
                while self._paused and not self._stop_event.is_set():
                    time.sleep(0.05)

                if act.type == "wait":
                    if act.params.get("random"):
                        lo = float(act.params.get("random_min", 0.1))
                        hi = float(act.params.get("random_max", 1.0))
                        secs = random.uniform(min(lo, hi), max(lo, hi))
                    else:
                        secs = float(act.params.get("seconds", 1.0))
                    if not self._wait_with_stop(secs):
                        break
                    continue

                p = act.params
                if p.get("x") is not None and p.get("y") is not None:
                    x, y = to_screen(p.get("x"), p.get("y"))
                else:
                    x, y = mx, my

                if act.type in ("mouse_click", "mouse_move", "mouse_down", "mouse_up") and p.get("use_macro_image"):
                    found_pos = self._locate_for_action(p, target_win)
                    if found_pos is None:
                        self.log(f"[{m.name}]   [{idx}/{len(m.actions)}] Macro image not found, skipping.")
                        continue
                    x = found_pos[0] + int(int(p.get("offset_x", 0)) * scale[0])
                    y = found_pos[1] + int(int(p.get("offset_y", 0)) * scale[1])

                self.log(f"[{m.name}]   [{idx}/{len(m.actions)}] ({method}) {act.summary()}")
                self._dispatch_action(act, int(x), int(y), hwnd, method, focus=focus_each, origin=origin)

                wait_after = float(p.get("wait_after", 0.0) or 0.0)
                if wait_after > 0:
                    if not self._wait_with_stop(wait_after):
                        break
                elif m.trigger.action_delay > 0:
                    if not self._wait_with_stop(m.trigger.action_delay):
                        break
        finally:
            if saved_rect is not None and hwnd and HAS_WIN32:
                try:
                    BackgroundInputDispatcher.restore_window_position(hwnd, saved_rect)
                except Exception:
                    pass

    def _run_loop(self):
        m = self.macro
        trig = m.trigger
        target_win = trig.target_window
        method = trig.input_method
        iteration = 0
        start_time = time.time()

        self.log(
            f"[{m.name}] ON (loop={'ON' if trig.loop_enabled else 'OFF'}, "
            f"cooldown={trig.cooldown_seconds}s, input={method})."
        )

        try:
            while not self._stop_event.is_set():
                if trig.max_cycles and iteration >= trig.max_cycles:
                    self.log(f"[{m.name}] Reached max cycles ({trig.max_cycles}).")
                    break
                if trig.stop_after_seconds and time.time() - start_time >= trig.stop_after_seconds:
                    self.log(f"[{m.name}] Reached time limit ({trig.stop_after_seconds}s).")
                    break

                iteration += 1
                matched_pos = self.wait_for_trigger(trig)
                if self._stop_event.is_set() or matched_pos is None:
                    break

                self._set_running_actions(True)
                self.log(f"[{m.name}] RUN cycle #{iteration} ({len(m.actions)} action(s))...")
                try:
                    self._execute_actions(matched_pos, target_win, method)
                finally:
                    self._set_running_actions(False)

                if self.on_run:
                    try:
                        self.on_run(m.name)
                    except Exception:
                        pass

                if self._stop_event.is_set():
                    break
                if trig.fire_once:
                    self.log(f"[{m.name}] Fire-once trigger matched; stopping.")
                    break
                if self._once:
                    self.log(f"[{m.name}] Run-once complete.")
                    break

                cd = max(0.0, float(trig.cooldown_seconds))
                if cd > 0:
                    self.cooldown_until = time.time() + cd
                    self.on_state_change(m.name, "CD")
                    self.log(f"[{m.name}] CD for {cd}s...")
                    if not self._wait_with_stop(cd):
                        break
                    self.cooldown_until = 0.0
                    self.on_state_change(m.name, "ON")

                if not trig.loop_enabled or self._stop_event.is_set():
                    break
                if not self._wait_with_stop(max(0.05, trig.loop_delay)):
                    break
        finally:
            self.cooldown_until = 0.0
            with self._state_lock:
                self._running_actions = False
            self._stop_event.set()
            self.log(f"[{m.name}] OFF.")
            self.on_state_change(self.macro.name, "OFF")


class MacroRunnerManager:
    def __init__(self, log_callback, on_state_change, on_run=None):
        self.log = log_callback
        self.on_state_change = on_state_change
        self.on_run = on_run
        self.workers: Dict[str, MacroWorker] = {}
        self.last_run: Dict[str, float] = {}

    def _new_worker(self, macro: Macro, once: bool = False) -> MacroWorker:
        macro_copy = Macro.from_dict(macro.to_dict())
        return MacroWorker(
            macro_copy,
            self.log,
            self.on_state_change,
            on_run=self._handle_run,
        )

    def _handle_run(self, name: str):
        self.last_run[name] = time.time()
        if self.on_run:
            self.on_run(name)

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

    def last_run_time(self, macro_name: str) -> float:
        return self.last_run.get(macro_name, 0.0)

    def start(self, macro: Macro):
        self.stop(macro.name)
        worker = self._new_worker(macro)
        self.workers[macro.name] = worker
        worker.start()

    def run_once(self, macro: Macro):
        self.stop(macro.name)
        worker = self._new_worker(macro, once=True)
        self.workers[macro.name] = worker
        worker.start(once=True)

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

    def pause_all(self):
        for w in self.workers.values():
            w.pause()

    def resume_all(self):
        for w in self.workers.values():
            w.resume()


def test_macro_match(macro: Macro) -> Dict[str, Any]:
    """U1: run the trigger once and return match details for a preview dialog."""
    trig = macro.trigger
    result: Dict[str, Any] = {
        "mode": trig.mode,
        "found": False,
        "confidence": 0.0,
        "position": None,
        "crop": None,
        "template": None,
        "error": "",
    }
    if trig.mode == "delay":
        result["found"] = True
        result["error"] = "Delay triggers always fire."
        return result

    try:
        screen, origin = CAPTURE_CACHE.get(trig.target_window)
    except Exception as exc:
        result["error"] = f"Capture failed: {exc}"
        return result

    view, base = _region_view(trig, screen, origin)

    if trig.mode in ("image", "image_absent"):
        paths = trig.all_templates()
        if not paths:
            result["error"] = "No template image configured."
            return result
        best = None
        for path in paths:
            template = load_template(abs_path(path))
            if template is None:
                continue
            match = match_template(view, template, 0.0)
            if match and (best is None or match[2] > best[0][2]):
                best = (match, template)
        if best is None:
            result["error"] = "Template could not be matched."
            return result
        match, template = best
        x, y, score = match
        th, tw = template.shape[:2]
        result["confidence"] = float(score)
        result["template"] = template
        result["found"] = score >= trig.confidence
        result["position"] = (base[0] + x + tw // 2, base[1] + y + th // 2)
        pad = 30
        cx0 = max(0, x - pad)
        cy0 = max(0, y - pad)
        cx1 = min(view.shape[1], x + tw + pad)
        cy1 = min(view.shape[0], y + th + pad)
        result["crop"] = view[cy0:cy1, cx0:cx1].copy()
        return result

    # text / text_absent
    target = trig.target_text.strip()
    if not target:
        result["error"] = "No text configured."
        return result
    gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    try:
        data = pytesseract.image_to_data(gray, output_type=pytesseract.Output.DICT)
    except Exception as exc:
        result["error"] = f"OCR failed: {exc}"
        return result
    pattern = None
    if trig.regex:
        try:
            pattern = re.compile(target, re.IGNORECASE)
        except re.error as exc:
            result["error"] = f"Invalid regex: {exc}"
            return result
    for i in range(len(data["text"])):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        if pattern is not None:
            hit = pattern.search(word) is not None
        else:
            hit = target.lower() in word.lower() or word.lower() in target.lower()
        if hit:
            result["found"] = True
            result["confidence"] = 1.0
            result["position"] = (
                base[0] + data["left"][i] + data["width"][i] // 2,
                base[1] + data["top"][i] + data["height"][i] // 2,
            )
            break
    if trig.mode == "text_absent":
        result["found"] = not result["found"]
    if not result["error"] and not result["found"] and trig.mode == "text":
        result["error"] = "Text not found on screen."
    return result
