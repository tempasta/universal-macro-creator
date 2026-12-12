"""Main Tk application: profiles, macro editing and runner control."""

import copy
import os
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from typing import Any, Dict, List, Optional, Tuple

from . import importexport, settings as settings_mod, storage
from .capture import CAPTURE_CACHE, ScreenCapture, aspect_ratio_matches, set_match_options
from .dialogs import (
    ActionEditorDialog,
    ExportDialog,
    HealthDialog,
    ImportDialog,
    MatchPreviewDialog,
    SettingsDialog,
    TriggerAdvancedDialog,
    WindowPickerDialog,
)
from .hotkeys import HotkeyManager
from .icon import make_icon
from .models import Action, Macro, MacroTrigger, Profile, iter_image_paths
from .overlays import RegionSelector, ScanVisualizerOverlay
from .paths import abs_path, profile_asset_dir, rel_path
from .theme import (
    PALETTE,
    apply_dark_theme,
    apply_dark_titlebar,
    style_listbox,
    style_text,
)
from .version import __version__
from .worker import MacroRunnerManager, test_macro_match


class ToolTip:
    def __init__(self, widget, text: str):
        self.widget = widget
        self.text = text
        self.tip: Optional[tk.Toplevel] = None
        self._job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._cancel()
        self._job = self.widget.after(600, self._show)

    def _cancel(self):
        if self._job:
            try:
                self.widget.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _show(self):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + 18
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            self.tip, text=self.text, bg=PALETTE["surface2"], fg=PALETTE["text"],
            relief="solid", borderwidth=1, padx=6, pady=3, font=("Segoe UI", 8),
        ).pack()

    def _hide(self, _e=None):
        self._cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None


class MacroApp(tk.Tk):
    def __init__(self):
        super().__init__()
        apply_dark_theme(self)
        self.settings = settings_mod.load_settings()
        self._apply_settings(self.settings)
        self.title(f"Universal Macro Creator v{__version__}")
        self.geometry(self.settings.get("geometry", "1120x760"))
        self.minsize(940, 620)

        self._log_entries: List[Tuple[str, str]] = []
        self._undo_stack: List[dict] = []
        self._redo_stack: List[dict] = []
        self._action_clipboard: Optional[Action] = None
        self._paused_all = False
        self._loading_form = False
        self._dirty = False
        self._drag_item: Optional[str] = None
        self._drag_y = 0
        self._dragging = False

        self.profiles: List[Profile] = []
        self.current_profile: Optional[Profile] = None
        self.macros: List[Macro] = []
        self.current_macro: Optional[Macro] = None

        self.manager = MacroRunnerManager(
            self.log, self._on_macro_state_change, on_run=self._on_macro_ran
        )
        self.snipper = RegionSelector(self)
        self.visualizer = ScanVisualizerOverlay(
            self,
            lambda: self.macros,
            self.manager.get_state,
            self.manager.cooldown_remaining,
        )
        self.hotkeys = HotkeyManager(lambda spec: self.after(0, lambda: self._handle_hotkey(spec)))

        self._build_ui()
        apply_dark_titlebar(self)
        self._icon = make_icon(self)
        if self._icon:
            try:
                self.iconphoto(True, self._icon)
            except Exception:
                pass

        self._load_state()
        self._bind_auto_sync()
        self._bind_shortcuts()
        self._refresh_hotkeys()
        self.hotkeys.start()
        self.after(200, self._tick_status_ui)
        self._schedule_autosave()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        left = ttk.Frame(self, width=390)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=8, pady=8)

        profile_card = ttk.LabelFrame(left, text="Profile", padding=6)
        profile_card.pack(fill=tk.X, pady=(0, 6))

        self.profile_var = tk.StringVar()
        self.profile_cb = ttk.Combobox(profile_card, textvariable=self.profile_var, state="readonly")
        self.profile_cb.pack(fill=tk.X)
        self.profile_cb.bind("<<ComboboxSelected>>", self._on_profile_changed)

        pbtns = ttk.Frame(profile_card)
        pbtns.pack(fill=tk.X, pady=(4, 2))
        ttk.Button(pbtns, text="New", command=self._new_profile).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)
        ttk.Button(pbtns, text="Rename", command=self._rename_profile).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)
        ttk.Button(pbtns, text="Delete", command=self._delete_profile).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        iobtns = ttk.Frame(profile_card)
        iobtns.pack(fill=tk.X, pady=(2, 0))
        ttk.Button(iobtns, text="Export Profile", command=self._export_profile).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)
        ttk.Button(iobtns, text="Export Macro", command=self._export_macro).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        iobtns2 = ttk.Frame(profile_card)
        iobtns2.pack(fill=tk.X, pady=(2, 0))
        ttk.Button(iobtns2, text="Import (Base64)", command=self._import_base64).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)
        ttk.Button(iobtns2, text="Import .txt", command=self._import_file).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        mbtns3 = ttk.Frame(profile_card)
        mbtns3.pack(fill=tk.X, pady=(2, 0))
        ttk.Button(mbtns3, text="Clean Unused Images", command=self._cleanup_assets).pack(fill=tk.X, padx=1)

        search_row = ttk.Frame(left)
        search_row.pack(fill=tk.X, pady=(2, 2))
        ttk.Label(search_row, text="Search:").pack(side=tk.LEFT)
        self.macro_filter_var = tk.StringVar()
        self.macro_filter_var.trace_add("write", lambda *_a: self._refresh_macro_list())
        ttk.Entry(search_row, textvariable=self.macro_filter_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        ttk.Label(left, text="Macros (click On to enable, double-click to run, drag to reorder)", font=("Segoe UI", 9, "bold")).pack(anchor="w")

        tree_frame = ttk.Frame(left)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=4)

        self.macro_tree = ttk.Treeview(
            tree_frame,
            columns=("on", "status", "name", "hotkey", "last", "mode"),
            show="headings",
            selectmode="browse",
            height=13,
        )
        for col, text, width, anchor in (
            ("on", "On", 32, "center"),
            ("status", "State", 66, "center"),
            ("name", "Macro Name", 118, "w"),
            ("hotkey", "Hotkey", 66, "center"),
            ("last", "Last Run", 62, "center"),
            ("mode", "Mode", 60, "center"),
        ):
            self.macro_tree.heading(col, text=text)
            self.macro_tree.column(col, width=width, anchor=anchor)

        self.macro_tree.tag_configure("running", foreground=PALETTE["success_fg"], background=PALETTE["success_bg"])
        self.macro_tree.tag_configure("armed", foreground=PALETTE["armed_fg"], background=PALETTE["armed_bg"])
        self.macro_tree.tag_configure("cooldown", foreground=PALETTE["warning_fg"], background=PALETTE["warning_bg"])
        self.macro_tree.tag_configure("stopped", foreground=PALETTE["muted"])
        self.macro_tree.tag_configure("disabled", foreground="#5b6675")

        self.macro_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.macro_tree.bind("<<TreeviewSelect>>", self._on_select_macro)
        self.macro_tree.bind("<Double-1>", lambda _e: self._toggle_selected())
        self.macro_tree.bind("<Button-1>", self._on_tree_press)
        self.macro_tree.bind("<B1-Motion>", self._on_tree_motion)
        self.macro_tree.bind("<ButtonRelease-1>", self._on_tree_release)

        toggle_card = ttk.LabelFrame(left, text="Selected Macro Control", padding=6)
        toggle_card.pack(fill=tk.X, pady=(4, 6))

        self.status_indicator_lbl = tk.Label(
            toggle_card, text="● OFF", fg=PALETTE["muted"], bg=PALETTE["bg"],
            font=("Segoe UI", 10, "bold"), anchor="w",
        )
        self.status_indicator_lbl.pack(side=tk.LEFT, padx=4)

        self.toggle_btn = ttk.Button(toggle_card, text="▶ Start Macro", command=self._toggle_selected)
        self.toggle_btn.pack(side=tk.RIGHT, padx=4)

        m_btns = ttk.Frame(left)
        m_btns.pack(fill=tk.X)
        ttk.Button(m_btns, text="New", command=self._new_macro).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(m_btns, text="Duplicate", command=self._duplicate_macro).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(m_btns, text="Delete", command=self._delete_macro).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(m_btns, text="Save All", command=self._save_macros).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)

        extra_btns = ttk.Frame(left)
        extra_btns.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(extra_btns, text="Run Once", command=self._run_once_selected).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(extra_btns, text="Test Match", command=self._test_match).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(extra_btns, text="Health Check", command=self._health_check).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)

        viz_btns = ttk.Frame(left)
        viz_btns.pack(fill=tk.X, pady=(6, 0))
        self.viz_btn = ttk.Button(viz_btns, text="Show Scan Visualizer Overlay", command=self._toggle_visualizer)
        self.viz_btn.pack(fill=tk.X, padx=2)

        settings_btns = ttk.Frame(left)
        settings_btns.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(settings_btns, text="⚙ App Settings", command=self._open_settings).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=2
        )
        ttk.Button(settings_btns, text="About", command=self._about).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=2
        )

        run_btns = ttk.Frame(left)
        run_btns.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(run_btns, text="Start All", command=self._start_all).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 2))
        ttk.Button(run_btns, text="Stop All", command=self._stop_all).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(run_btns, text="Pause All", command=self._toggle_pause_all).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(2, 0))

        right = ttk.Frame(self)
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=8, pady=8)

        trig_box = ttk.LabelFrame(right, text="Trigger, Loop & Input Configuration (Auto-applied)", padding=8)
        trig_box.pack(fill=tk.X)

        ttk.Label(trig_box, text="Macro Name:").grid(row=0, column=0, sticky="w")
        self.name_var = tk.StringVar()
        ttk.Entry(trig_box, textvariable=self.name_var, width=26).grid(row=0, column=1, sticky="w", padx=4)

        ttk.Label(trig_box, text="Trigger Type:").grid(row=0, column=2, sticky="w", padx=(10, 0))
        self.mode_var = tk.StringVar(value="image")
        mode_cb = ttk.Combobox(
            trig_box, textvariable=self.mode_var,
            values=["image", "image_absent", "text", "text_absent", "delay"],
            state="readonly", width=13,
        )
        mode_cb.grid(row=0, column=3, sticky="w", padx=4)
        mode_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_trigger_mode_changed())

        ttk.Label(trig_box, text="Scan Target:").grid(row=1, column=0, sticky="w", pady=4)
        self.win_var = tk.StringVar(value="Full Monitor")
        self.win_cb = ttk.Combobox(trig_box, textvariable=self.win_var, values=ScreenCapture.list_windows(), width=24)
        self.win_cb.grid(row=1, column=1, sticky="w", padx=4, pady=4)
        win_btns = ttk.Frame(trig_box)
        win_btns.grid(row=1, column=2, sticky="w", padx=4)
        ttk.Button(win_btns, text="Refresh", width=8, command=self._refresh_windows).pack(side=tk.LEFT)
        ttk.Button(win_btns, text="Pick...", width=8, command=self._pick_window).pack(side=tk.LEFT, padx=2)

        ttk.Label(trig_box, text="Input Method:").grid(row=1, column=3, sticky="w")
        self.input_method_var = tk.StringVar(value="sendmessage_activate")
        input_cb = ttk.Combobox(
            trig_box,
            textvariable=self.input_method_var,
            values=[
                "sendmessage_activate", "shift_window_activate", "postmessage_child",
                "focus_restore_sendinput", "sendinput", "postmessage", "pyautogui",
            ],
            state="readonly", width=21,
        )
        input_cb.grid(row=1, column=4, sticky="w", padx=4)

        self.dynamic_trig_frame = ttk.Frame(trig_box)
        self.dynamic_trig_frame.grid(row=2, column=0, columnspan=5, sticky="ew", pady=4)

        self.snip_btn = ttk.Button(self.dynamic_trig_frame, text="Select Screen Region & Save Image", command=self._pick_region)
        self.region_lbl = ttk.Label(self.dynamic_trig_frame, text="Region: None | Image: None")
        self.clear_region_btn = ttk.Button(self.dynamic_trig_frame, text="Clear Region", command=self._clear_region)
        self.whole_screen_var = tk.BooleanVar(value=False)
        self.whole_screen_cb = ttk.Checkbutton(
            self.dynamic_trig_frame, text="Scan whole screen (ignore saved region)", variable=self.whole_screen_var,
        )
        self.conf_lbl = ttk.Label(self.dynamic_trig_frame, text="Confidence (0-1):")
        self.conf_var = tk.StringVar(value="0.85")
        self.conf_entry = ttk.Entry(self.dynamic_trig_frame, textvariable=self.conf_var, width=10)
        self.text_lbl = ttk.Label(self.dynamic_trig_frame, text="Text to Find:")
        self.text_var = tk.StringVar()
        self.text_entry = ttk.Entry(self.dynamic_trig_frame, textvariable=self.text_var, width=26)
        self.delay_lbl = ttk.Label(self.dynamic_trig_frame, text="Preset Delay (s):")
        self.delay_var = tk.StringVar(value="1.0")
        self.delay_entry = ttk.Entry(self.dynamic_trig_frame, textvariable=self.delay_var, width=10)

        ttk.Label(trig_box, text="Cooldown (s):").grid(row=3, column=0, sticky="w", pady=4)
        self.cooldown_var = tk.StringVar(value="2.0")
        ttk.Entry(trig_box, textvariable=self.cooldown_var, width=10).grid(row=3, column=1, sticky="w", padx=4)

        self.loop_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(trig_box, text="Loop Continuously", variable=self.loop_var).grid(row=3, column=2, sticky="w", pady=2)

        ttk.Label(trig_box, text="Loop Delay (s):").grid(row=3, column=3, sticky="w")
        self.loop_delay_var = tk.StringVar(value="0.5")
        ttk.Entry(trig_box, textvariable=self.loop_delay_var, width=10).grid(row=3, column=4, sticky="w", padx=4)

        adv_btn = ttk.Button(trig_box, text="Advanced Trigger...", command=self._open_advanced)
        adv_btn.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ToolTip(adv_btn, "Multiple templates, regex, fire-once, hotkey, stop conditions")

        self._update_trigger_fields_visibility()

        act_box = ttk.LabelFrame(right, text="Actions Sequence (Double-click an action to Edit)", padding=8)
        act_box.pack(fill=tk.BOTH, expand=True, pady=8)

        self.action_listbox = tk.Listbox(act_box, height=8)
        style_listbox(self.action_listbox, font=("Segoe UI", 9))
        self.action_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.action_listbox.bind("<Double-1>", lambda _e: self._edit_action())
        self.action_listbox.bind("<Delete>", lambda _e: self._remove_action())

        a_btns = ttk.Frame(act_box)
        a_btns.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 0))
        ttk.Button(a_btns, text="+ Add Action", command=self._add_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Edit Action", command=self._edit_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Remove", command=self._remove_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Move Up", command=lambda: self._move_action(-1)).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Move Down", command=lambda: self._move_action(1)).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Duplicate", command=self._duplicate_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Copy", command=self._copy_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Paste", command=self._paste_action).pack(fill=tk.X, pady=2)

        log_box = ttk.LabelFrame(right, text="Execution Log", padding=6)
        log_box.pack(fill=tk.BOTH, expand=True)

        log_bar = ttk.Frame(log_box)
        log_bar.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(log_bar, text="Level:").pack(side=tk.LEFT)
        self.log_level_var = tk.StringVar(value="All")
        lvl_cb = ttk.Combobox(log_bar, textvariable=self.log_level_var, values=["All", "Info", "Warning", "Error"], state="readonly", width=9)
        lvl_cb.pack(side=tk.LEFT, padx=4)
        lvl_cb.bind("<<ComboboxSelected>>", lambda _e: self._render_log())
        ttk.Label(log_bar, text="Find:").pack(side=tk.LEFT, padx=(8, 0))
        self.log_search_var = tk.StringVar()
        self.log_search_var.trace_add("write", lambda *_a: self._render_log())
        ttk.Entry(log_bar, textvariable=self.log_search_var, width=18).pack(side=tk.LEFT, padx=4)
        ttk.Button(log_bar, text="Clear", command=self._clear_log).pack(side=tk.RIGHT, padx=2)
        ttk.Button(log_bar, text="Save Log...", command=self._save_log).pack(side=tk.RIGHT, padx=2)

        self.log_text = tk.Text(log_box, height=6, state=tk.DISABLED)
        style_text(self.log_text, font=("Consolas", 9))
        self.log_text.tag_configure("error", foreground=PALETTE["danger"])
        self.log_text.tag_configure("warning", foreground=PALETTE["warning"])
        self.log_text.tag_configure("info", foreground=PALETTE["text"])
        self.log_text.pack(fill=tk.BOTH, expand=True)

    @staticmethod
    def _short_name(path: str, max_len: int = 22) -> str:
        if not path:
            return "None"
        name = os.path.basename(path)
        return name if len(name) <= max_len else f"{name[: max_len - 3]}..."

    # --------------------------------------------------------- Tree / status
    def _on_tree_press(self, event):
        col = self.macro_tree.identify_column(event.x)
        row = self.macro_tree.identify_row(event.y)
        if col == "#1" and row:
            idx = int(row)
            if 0 <= idx < len(self.macros):
                self._push_undo()
                self.macros[idx].enabled = not self.macros[idx].enabled
                self._mark_dirty(True)
                self._refresh_macro_list()
                self._refresh_hotkeys()
            return "break"
        self._drag_item = row or None
        self._drag_y = event.y
        self._dragging = False

    def _on_tree_motion(self, event):
        if self._drag_item and abs(event.y - self._drag_y) > 10:
            self._dragging = True

    def _on_tree_release(self, event):
        if not self._dragging or not self._drag_item:
            self._drag_item = None
            return
        self._dragging = False
        src_row = self._drag_item
        self._drag_item = None
        dst_row = self.macro_tree.identify_row(event.y)
        if not dst_row or dst_row == src_row:
            return
        try:
            src = int(src_row)
            dst = int(dst_row)
        except ValueError:
            return
        if not (0 <= src < len(self.macros) and 0 <= dst < len(self.macros)):
            return
        self._push_undo()
        macro = self.macros.pop(src)
        self.macros.insert(dst, macro)
        self._mark_dirty(True)
        self._refresh_macro_list()

    def _tick_status_ui(self):
        try:
            for idx, m in enumerate(self.macros):
                iid = str(idx)
                if not self.macro_tree.exists(iid):
                    continue
                state = self.manager.get_state(m.name)
                cd = self.manager.cooldown_remaining(m.name)
                status_txt, tag = self._status_for(m, state, cd)
                last = m.last_run or self.manager.last_run_time(m.name)
                values = (
                    "✓" if m.enabled else "✗",
                    status_txt,
                    m.name,
                    m.hotkey or "—",
                    self._fmt_last(last),
                    m.trigger.mode,
                )
                if self.macro_tree.item(iid, "values") != values:
                    self.macro_tree.item(iid, values=values, tags=(tag,))
            self._update_selected_indicator()
        except tk.TclError:
            pass
        self.after(250, self._tick_status_ui)

    @staticmethod
    def _fmt_last(ts: float) -> str:
        if not ts:
            return "—"
        try:
            return time.strftime("%H:%M:%S", time.localtime(ts))
        except Exception:
            return "—"

    def _status_for(self, m: Macro, state: str, cd: float) -> Tuple[str, str]:
        if not m.enabled:
            return "— off", "disabled"
        if state == "RUN":
            return "● RUN", "running"
        if state == "CD":
            return f"⏳ CD {cd:.1f}s", "cooldown"
        if state == "ON":
            return "● ON", "armed"
        return "○ OFF", "stopped"

    def _on_macro_ran(self, name: str):
        for m in self.macros:
            if m.name == name:
                m.last_run = time.time()
                break

    def _on_macro_state_change(self, _macro_name: str, _executing: bool):
        self.after(0, self._update_selected_indicator)

    def _update_selected_indicator(self):
        if not self.current_macro:
            self.status_indicator_lbl.config(text="● OFF", fg=PALETTE["muted"])
            self.toggle_btn.config(text="▶ Start Macro")
            return
        state = self.manager.get_state(self.current_macro.name)
        cd = self.manager.cooldown_remaining(self.current_macro.name)
        if state == "RUN":
            self.status_indicator_lbl.config(text="● RUN", fg=PALETTE["success"])
            self.toggle_btn.config(text="■ Stop Macro")
        elif state == "CD":
            self.status_indicator_lbl.config(text=f"⏳ CD ({cd:.1f}s)", fg=PALETTE["warning"])
            self.toggle_btn.config(text="■ Stop Macro")
        elif state == "ON":
            self.status_indicator_lbl.config(text="● ON", fg=PALETTE["accent"])
            self.toggle_btn.config(text="■ Stop Macro")
        else:
            self.status_indicator_lbl.config(text="● OFF", fg=PALETTE["muted"])
            self.toggle_btn.config(text="▶ Start Macro")

    def _refresh_windows(self):
        self.win_cb["values"] = ScreenCapture.list_windows()

    def _refresh_macro_list(self):
        selected_idx = None
        if self.current_macro and self.current_macro in self.macros:
            selected_idx = self.macros.index(self.current_macro)
        query = self.macro_filter_var.get().strip().lower() if hasattr(self, "macro_filter_var") else ""

        for item in self.macro_tree.get_children():
            self.macro_tree.delete(item)

        for idx, m in enumerate(self.macros):
            if query and query not in m.name.lower() and query not in m.trigger.mode.lower():
                continue
            state = self.manager.get_state(m.name)
            cd = self.manager.cooldown_remaining(m.name)
            status_txt, tag = self._status_for(m, state, cd)
            last = m.last_run or self.manager.last_run_time(m.name)
            self.macro_tree.insert(
                "", tk.END, iid=str(idx),
                values=(
                    "✓" if m.enabled else "✗", status_txt, m.name,
                    m.hotkey or "—", self._fmt_last(last), m.trigger.mode,
                ),
                tags=(tag,),
            )

        if selected_idx is not None and self.macro_tree.exists(str(selected_idx)):
            self.macro_tree.selection_set(str(selected_idx))

    def _refresh_action_list(self):
        self.action_listbox.delete(0, tk.END)
        if not self.current_macro:
            return
        for i, a in enumerate(self.current_macro.actions, start=1):
            self.action_listbox.insert(tk.END, f"{i}. {a.summary()}")

    def _bind_auto_sync(self):
        for var in (
            self.name_var, self.win_var, self.input_method_var, self.conf_var,
            self.whole_screen_var, self.text_var, self.delay_var, self.cooldown_var,
            self.loop_var, self.loop_delay_var,
        ):
            var.trace_add("write", lambda *_args: self._on_form_var_changed())

    def _bind_shortcuts(self):
        self.bind_all("<Control-s>", lambda _e: self._save_macros())
        self.bind_all("<Control-z>", lambda _e: self._undo())
        self.bind_all("<Control-y>", lambda _e: self._redo())
        self.bind_all("<Control-Shift-Z>", lambda _e: self._redo())

    def _on_form_var_changed(self):
        if self._loading_form or not self.current_macro:
            return
        self._sync_form_to_macro(silent=True)

    def _on_trigger_mode_changed(self):
        self._update_trigger_fields_visibility()
        if not self._loading_form and self.current_macro:
            self._sync_form_to_macro(silent=True)

    def _update_trigger_fields_visibility(self):
        for w in self.dynamic_trig_frame.winfo_children():
            w.grid_forget()
        mode = self.mode_var.get()
        if mode in ("image", "image_absent"):
            self.snip_btn.config(text="Select Screen Region & Save Image")
            self.snip_btn.grid(row=0, column=0, sticky="w", pady=2)
            self.clear_region_btn.grid(row=0, column=1, sticky="w", padx=4, pady=2)
            self.whole_screen_cb.grid(row=0, column=2, columnspan=3, sticky="w", padx=8, pady=2)
            self.region_lbl.config(wraplength=620)
            self.region_lbl.grid(row=1, column=0, columnspan=5, sticky="w", padx=2, pady=(0, 3))
            self.conf_lbl.grid(row=2, column=0, sticky="w", pady=3)
            self.conf_entry.grid(row=2, column=1, sticky="w", padx=4, pady=3)
        elif mode in ("text", "text_absent"):
            self.snip_btn.config(text="Select Scan Region (Optional)")
            self.snip_btn.grid(row=0, column=0, sticky="w", pady=2)
            self.clear_region_btn.grid(row=0, column=1, sticky="w", padx=4, pady=2)
            self.whole_screen_cb.grid(row=0, column=2, columnspan=3, sticky="w", padx=8, pady=2)
            self.region_lbl.config(wraplength=620)
            self.region_lbl.grid(row=1, column=0, columnspan=5, sticky="w", padx=2, pady=(0, 3))
            self.text_lbl.grid(row=2, column=0, sticky="w", pady=3)
            self.text_entry.grid(row=2, column=1, columnspan=3, sticky="w", padx=4, pady=3)
        elif mode == "delay":
            self.delay_lbl.grid(row=0, column=0, sticky="w", pady=3)
            self.delay_entry.grid(row=0, column=1, sticky="w", padx=4, pady=3)

    def _toggle_visualizer(self):
        active = self.visualizer.toggle()
        self.viz_btn.config(text="Hide Scan Visualizer Overlay" if active else "Show Scan Visualizer Overlay")

    def _about(self):
        messagebox.showinfo(
            "About",
            f"Universal Macro Creator v{__version__}\n\nScreen-detection macro tool.\n"
            "Profiles, Base64 import/export, background input.",
            parent=self,
        )

    def _apply_settings(self, data: Dict[str, Any]):
        set_match_options(grayscale=bool(data.get("grayscale_matching", True)))
        try:
            interval = float(data.get("capture_interval", 0.12))
        except (TypeError, ValueError):
            interval = 0.12
        CAPTURE_CACHE.interval = max(0.02, interval)

    def _open_settings(self):
        methods = [
            "sendmessage_activate", "shift_window_activate", "postmessage_child",
            "focus_restore_sendinput", "sendinput", "postmessage", "pyautogui",
        ]
        dlg = SettingsDialog(self, self.settings, methods)
        self.wait_window(dlg)
        if not dlg.result:
            return
        self.settings.update(dlg.result)
        settings_mod.save_settings(self.settings)
        self._apply_settings(self.settings)
        self._refresh_hotkeys()
        self.log("App settings updated.")

    # ------------------------------------------------------------- Logging
    @staticmethod
    def _classify(msg: str) -> str:
        low = msg.lower()
        if any(w in low for w in ("error", "failed", "exception", "traceback")):
            return "error"
        if any(w in low for w in ("warn", "missing", "not found", "invalid", "skipped", "no template")):
            return "warning"
        return "info"

    def log(self, msg: str):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        level = self._classify(msg)

        def _append():
            self._log_entries.append((level, line))
            if len(self._log_entries) > 3000:
                del self._log_entries[:1000]
            if self._passes_filter(level, line):
                self._insert_log_line(level, line)
        self.after(0, _append)

    def _passes_filter(self, level: str, line: str) -> bool:
        want = self.log_level_var.get() if hasattr(self, "log_level_var") else "All"
        if want != "All" and level.lower() != want.lower():
            return False
        query = self.log_search_var.get().strip().lower() if hasattr(self, "log_search_var") else ""
        return not query or query in line.lower()

    def _insert_log_line(self, level: str, line: str):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n", level)
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _render_log(self):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        for level, line in self._log_entries:
            if self._passes_filter(level, line):
                self.log_text.insert(tk.END, line + "\n", level)
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log(self):
        self._log_entries.clear()
        self._render_log()

    def _save_log(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="Save Log", defaultextension=".txt",
            filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(line for _lvl, line in self._log_entries))
            self.log(f"Saved log to {os.path.basename(path)}.")
        except OSError as exc:
            messagebox.showerror("Save Failed", str(exc), parent=self)

    # ------------------------------------------------------------ Undo/Redo
    def _snapshot(self) -> dict:
        return {
            "profiles": [p.to_dict() for p in self.profiles],
            "active": self.current_profile.name if self.current_profile else "",
            "macro": self.current_macro.name if self.current_macro else "",
        }

    def _push_undo(self):
        if not self.profiles:
            return
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > 60:
            del self._undo_stack[0]
        self._redo_stack.clear()

    def _restore_snapshot(self, snap: dict):
        self.manager.stop_all()
        profiles = [Profile.from_dict(p) for p in snap.get("profiles", [])]
        if not profiles:
            return
        self.profiles = profiles
        active = snap.get("active", "")
        profile = next((p for p in profiles if p.name == active), profiles[0])
        self.current_profile = profile
        self.macros = profile.macros
        target = snap.get("macro", "")
        self.current_macro = next((m for m in self.macros if m.name == target), self.macros[0] if self.macros else None)
        self._refresh_profile_list()
        self._refresh_macro_list()
        if self.current_macro:
            self._load_macro_to_form(self.current_macro)
        else:
            self._clear_form()
        self._refresh_hotkeys()
        self._mark_dirty(True)

    def _undo(self):
        if not self._undo_stack:
            self.log("Nothing to undo.")
            return
        self._redo_stack.append(self._snapshot())
        self._restore_snapshot(self._undo_stack.pop())
        self.log("Undo.")

    def _redo(self):
        if not self._redo_stack:
            self.log("Nothing to redo.")
            return
        self._undo_stack.append(self._snapshot())
        self._restore_snapshot(self._redo_stack.pop())
        self.log("Redo.")

    # -------------------------------------------------------------- Hotkeys
    def _refresh_hotkeys(self):
        bindings: Dict[str, object] = {}
        pause_spec = (self.settings.get("pause_hotkey") or "").strip()
        if pause_spec:
            bindings[pause_spec] = self._toggle_pause_all
        for m in self.macros:
            spec = (m.hotkey or "").strip()
            if spec:
                bindings[spec] = (lambda name=m.name: self._toggle_macro_by_name(name))
        self.hotkeys.set_bindings(bindings)

    def _handle_hotkey(self, spec: str):
        pause_spec = (self.settings.get("pause_hotkey") or "").strip()
        if spec == pause_spec:
            self._toggle_pause_all()
            return
        for m in self.macros:
            if (m.hotkey or "").strip() == spec:
                self._toggle_macro_by_name(m.name)
                return

    def _toggle_macro_by_name(self, name: str):
        macro = next((m for m in self.macros if m.name == name), None)
        if macro:
            self.current_macro = macro
            self._load_macro_to_form(macro)
            self._toggle_selected()

    # ------------------------------------------------------------- Profiles
    def _refresh_profile_list(self):
        self.profile_cb["values"] = [p.name for p in self.profiles]
        if self.current_profile:
            self.profile_var.set(self.current_profile.name)

    def _switch_profile(self, profile: Profile, mark_dirty: bool = True):
        self.manager.stop_all()
        self.current_profile = profile
        self.macros = profile.macros
        self.current_macro = self.macros[0] if self.macros else None
        self._refresh_profile_list()
        self._refresh_macro_list()
        if self.current_macro:
            self._load_macro_to_form(self.current_macro)
        else:
            self._clear_form()
        self._refresh_hotkeys()
        if mark_dirty:
            self._mark_dirty(True)

    def _on_profile_changed(self, _event=None):
        name = self.profile_var.get()
        if self.current_profile and name == self.current_profile.name:
            return
        profile = next((p for p in self.profiles if p.name == name), None)
        if profile:
            self._switch_profile(profile)

    def _new_profile(self):
        name = simpledialog.askstring("New Profile", "Enter profile name:", parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        if any(p.name == name for p in self.profiles):
            messagebox.showerror("Duplicate Name", f"A profile named '{name}' already exists.", parent=self)
            return
        self._push_undo()
        profile = Profile(name=name, macros=[])
        self.profiles.append(profile)
        self._save_state()
        self._switch_profile(profile)
        self.log(f"Created profile '{name}'.")

    def _rename_profile(self):
        if not self.current_profile:
            return
        old = self.current_profile.name
        new = simpledialog.askstring("Rename Profile", "Profile name:", initialvalue=old, parent=self)
        if not new or not new.strip() or new.strip() == old:
            return
        new = new.strip()
        if any(p.name == new for p in self.profiles):
            messagebox.showerror("Duplicate Name", f"A profile named '{new}' already exists.", parent=self)
            return
        self._push_undo()
        self.current_profile.name = new
        self._save_state()
        self._refresh_profile_list()
        self.log(f"Renamed profile '{old}' -> '{new}'.")

    def _delete_profile(self):
        if not self.current_profile:
            return
        name = self.current_profile.name
        if self.settings.get("confirm_delete", True) and not messagebox.askyesno(
            "Delete Profile", f"Delete profile '{name}' and its macros?", parent=self
        ):
            return
        self._push_undo()
        self.manager.stop_all()
        self.profiles = [p for p in self.profiles if p is not self.current_profile]
        if not self.profiles:
            self.profiles = [Profile(name="Default", macros=[])]
        self._save_state()
        self._switch_profile(self.profiles[0], mark_dirty=False)
        self.log(f"Deleted profile '{name}'.")

    def _clear_form(self):
        self._loading_form = True
        try:
            self.name_var.set("")
            self.mode_var.set("image")
            self.win_var.set("Full Monitor")
            self.input_method_var.set(
                self.settings.get("default_input_method", "sendmessage_activate")
            )
            self.cooldown_var.set(str(self.settings.get("default_cooldown", 2.0)))
            self.conf_var.set(str(self.settings.get("default_confidence", 0.85)))
            self.whole_screen_var.set(False)
            self.text_var.set("")
            self.delay_var.set("1.0")
            self.loop_var.set(True)
            self.loop_delay_var.set(str(self.settings.get("default_loop_delay", 0.5)))
            self.region_lbl.config(text="Region: None | Image: None")
            self._update_trigger_fields_visibility()
            self.action_listbox.delete(0, tk.END)
            self._update_selected_indicator()
        finally:
            self._loading_form = False

    # --------------------------------------------------------- Import/Export
    def _export_profile(self):
        if not self.current_profile:
            messagebox.showinfo("No Profile", "Select a profile first.", parent=self)
            return
        try:
            data = importexport.export_profile_b64(self.current_profile)
        except Exception as exc:
            messagebox.showerror("Export Failed", str(exc), parent=self)
            return
        self.log(f"Exported profile '{self.current_profile.name}'.")
        ExportDialog(self, f"Export Profile - {self.current_profile.name}", data)

    def _export_macro(self):
        if not self.current_macro:
            messagebox.showinfo("No Macro", "Select a macro first.", parent=self)
            return
        try:
            data = importexport.export_macro_b64(self.current_macro)
        except Exception as exc:
            messagebox.showerror("Export Failed", str(exc), parent=self)
            return
        self.log(f"Exported macro '{self.current_macro.name}'.")
        ExportDialog(self, f"Export Macro - {self.current_macro.name}", data)

    def _import_base64(self):
        dlg = ImportDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self._import_string(dlg.result)

    def _import_file(self):
        path = filedialog.askopenfilename(
            parent=self, title="Import from .txt",
            filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = fh.read()
        except OSError as exc:
            messagebox.showerror("Read Failed", str(exc), parent=self)
            return
        self._import_string(content)

    def _import_string(self, text: str):
        try:
            payload = importexport.decode_import(text)
        except Exception as exc:
            messagebox.showerror("Invalid Import", f"Could not decode import string:\n{exc}", parent=self)
            return
        self._push_undo()
        kind = payload.get("type")
        if kind == "profile":
            name = importexport.unique_profile_name(
                payload.get("name") or "Imported Profile", [p.name for p in self.profiles],
            )
            macros = importexport.materialize_macros(name, payload)
            profile = Profile(name=name, macros=macros)
            self.profiles.append(profile)
            self._save_state()
            self._switch_profile(profile)
            self.log(f"Imported profile '{name}' ({len(macros)} macro(s)).")
        elif kind == "macro":
            if not self.current_profile:
                profile = Profile(name="Default", macros=[])
                self.profiles.append(profile)
                self._switch_profile(profile, mark_dirty=False)
            macros = importexport.materialize_macros(self.current_profile.name, payload)
            existing = [m.name for m in self.macros]
            for macro in macros:
                macro.name = importexport.unique_macro_name(macro.name, existing)
                existing.append(macro.name)
                self.macros.append(macro)
            self._save_state()
            self._refresh_macro_list()
            self._refresh_hotkeys()
            if macros and self.current_macro is None:
                self.current_macro = macros[0]
                self._load_macro_to_form(self.current_macro)
            self.log(f"Imported {len(macros)} macro(s) into profile '{self.current_profile.name}'.")

    # ----------------------------------------------------------- Macro CRUD
    def _new_macro(self):
        if not self.current_profile:
            messagebox.showinfo("No Profile", "Create or select a profile first.", parent=self)
            return
        name = simpledialog.askstring("New Macro", "Enter macro name:", parent=self)
        if not name or not name.strip():
            return
        self._push_undo()
        m = Macro(name=name.strip(), trigger=MacroTrigger(
            mode="image",
            confidence=float(self.settings.get("default_confidence", 0.85)),
            cooldown_seconds=float(self.settings.get("default_cooldown", 2.0)),
            loop_delay=float(self.settings.get("default_loop_delay", 0.5)),
            input_method=self.settings.get("default_input_method", "sendmessage_activate"),
        ))
        self.macros.append(m)
        self.current_macro = m
        self._refresh_macro_list()
        self._load_macro_to_form(m)
        self._mark_dirty(True)

    def _duplicate_macro(self):
        if not self.current_macro:
            return
        self._push_undo()
        copy_macro = Macro.from_dict(self.current_macro.to_dict())
        existing = [m.name for m in self.macros]
        copy_macro.name = importexport.unique_macro_name(copy_macro.name, existing)
        idx = self.macros.index(self.current_macro)
        self.macros.insert(idx + 1, copy_macro)
        self.current_macro = copy_macro
        self._refresh_macro_list()
        self._load_macro_to_form(copy_macro)
        self._refresh_hotkeys()
        self._mark_dirty(True)
        self.log(f"Duplicated macro as '{copy_macro.name}'.")

    def _delete_macro(self):
        if not self.current_macro:
            return
        if self.settings.get("confirm_delete", True) and not messagebox.askyesno(
            "Delete Macro", f"Delete macro '{self.current_macro.name}'?", parent=self
        ):
            return
        self._push_undo()
        self.manager.stop(self.current_macro.name)
        self.macros.remove(self.current_macro)
        self.current_macro = self.macros[0] if self.macros else None
        self._refresh_macro_list()
        if self.current_macro:
            self._load_macro_to_form(self.current_macro)
        else:
            self._clear_form()
        self._refresh_hotkeys()
        self._mark_dirty(True)

    def _on_select_macro(self, _event):
        sel = self.macro_tree.selection()
        if not sel:
            return
        try:
            idx = int(sel[0])
        except ValueError:
            return
        if 0 <= idx < len(self.macros):
            self.current_macro = self.macros[idx]
            self._load_macro_to_form(self.current_macro)

    def _load_macro_to_form(self, m: Macro):
        self._loading_form = True
        try:
            self.name_var.set(m.name)
            self.mode_var.set(m.trigger.mode)
            self.win_var.set(m.trigger.target_window)
            self.input_method_var.set(m.trigger.input_method)
            self.cooldown_var.set(str(m.trigger.cooldown_seconds))
            self.conf_var.set(str(m.trigger.confidence))
            self.whole_screen_var.set(m.trigger.scan_whole_screen)
            self.text_var.set(m.trigger.target_text)
            self.delay_var.set(str(m.trigger.delay_seconds))
            self.loop_var.set(m.trigger.loop_enabled)
            self.loop_delay_var.set(str(m.trigger.loop_delay))
            reg_str = str(m.trigger.region) if m.trigger.region else "None"
            img_str = self._short_name(m.trigger.template_path)
            self.region_lbl.config(text=f"Region: {reg_str} | Image: {img_str}")
            self._update_trigger_fields_visibility()
            self._refresh_action_list()
            self._update_selected_indicator()
        finally:
            self._loading_form = False

    def _sync_form_to_macro(self, silent: bool = False) -> bool:
        if not self.current_macro:
            return False
        m = self.current_macro
        old_name = m.name
        new_name = self.name_var.get().strip() or m.name
        if old_name != new_name and self.manager.is_enabled(old_name):
            self.manager.stop(old_name)

        m.name = new_name
        m.trigger.mode = self.mode_var.get()
        previous_target = m.trigger.target_window
        m.trigger.target_window = self.win_var.get()
        if m.trigger.target_window and m.trigger.target_window != "Full Monitor":
            if previous_target != m.trigger.target_window or m.trigger.window_size is None:
                geo = ScreenCapture.window_client_geometry(m.trigger.target_window)
                if geo is not None:
                    m.trigger.window_size = (int(geo[2]), int(geo[3]))
        else:
            m.trigger.window_size = None
        m.trigger.input_method = self.input_method_var.get()
        m.trigger.scan_whole_screen = bool(self.whole_screen_var.get())
        m.trigger.target_text = self.text_var.get()
        m.trigger.loop_enabled = bool(self.loop_var.get())

        try:
            if self.cooldown_var.get().strip():
                m.trigger.cooldown_seconds = float(self.cooldown_var.get())
            if self.conf_var.get().strip():
                m.trigger.confidence = float(self.conf_var.get())
            if self.delay_var.get().strip():
                m.trigger.delay_seconds = float(self.delay_var.get())
            if self.loop_delay_var.get().strip():
                m.trigger.loop_delay = float(self.loop_delay_var.get())
        except ValueError:
            if not silent:
                messagebox.showerror("Invalid Number", "Check cooldown, confidence, delay, and loop delay values.")
            return False

        self._refresh_macro_list()
        self._update_selected_indicator()
        self._mark_dirty(True)
        return True

    def _open_advanced(self):
        if not self.current_macro or not self.current_profile:
            return
        if not self._sync_form_to_macro(silent=True):
            return
        self._push_undo()
        dlg = TriggerAdvancedDialog(self, self.current_macro, self.current_profile.name)
        self.wait_window(dlg)
        if dlg.result:
            self._load_macro_to_form(self.current_macro)
            self._refresh_macro_list()
            self._refresh_hotkeys()
            self._mark_dirty(True)
            self.log(f"Updated advanced trigger for '{self.current_macro.name}'.")

    def _clear_region(self):
        if not self.current_macro:
            return
        self._push_undo()
        self.current_macro.trigger.region = None
        self.current_macro.trigger.template_path = ""
        self._load_macro_to_form(self.current_macro)
        self._mark_dirty(True)

    def _pick_region(self):
        if not self.current_macro:
            messagebox.showinfo("Select Macro", "Create or select a macro first.")
            return
        if not self.current_profile:
            return
        save_dir = abs_path(profile_asset_dir(self.current_profile.name))
        res = self.snipper.snip(save_prefix=self.current_macro.name.replace(" ", "_"), save_dir=save_dir)
        if res:
            rect, path = res
            self._push_undo()
            target = self.win_var.get().strip()
            if target and target != "Full Monitor":
                geo = ScreenCapture.window_client_geometry(target)
                if geo is not None:
                    cx, cy, cw, ch = geo
                    rx, ry, rw, rh = rect
                    rect = (max(0, rx - cx), max(0, ry - cy), rw, rh)
                    self.current_macro.trigger.window_size = (int(cw), int(ch))
            self.current_macro.trigger.region = rect
            self.current_macro.trigger.template_path = rel_path(path)
            self._load_macro_to_form(self.current_macro)
            self._mark_dirty(True)
            self.log(f"Captured region {rect} -> {rel_path(path)}")

    def _pick_window(self):
        dlg = WindowPickerDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self.win_var.set(dlg.result)
            self.log(f"Target window set to '{dlg.result}'.")

    def _window_origin(self) -> Optional[Tuple[int, int]]:
        target = self.win_var.get().strip()
        if not target or target == "Full Monitor":
            return None
        geo = ScreenCapture.window_client_geometry(target)
        if geo is None:
            return None
        return int(geo[0]), int(geo[1])

    # ------------------------------------------------------------- Actions
    def _add_action(self):
        if not self.current_macro:
            return
        default_xy = None
        if self.current_macro.trigger.region:
            rx, ry, rw, rh = self.current_macro.trigger.region
            default_xy = (rx + rw // 2, ry + rh // 2)
        dlg = ActionEditorDialog(
            self, default_xy=default_xy, existing_action=None,
            macro_template_path=self.current_macro.trigger.template_path,
            window_origin=self._window_origin(),
        )
        self.wait_window(dlg)
        if dlg.result:
            self._push_undo()
            self.current_macro.actions.append(dlg.result)
            self._refresh_action_list()
            self._mark_dirty(True)

    def _edit_action(self):
        if not self.current_macro:
            return
        sel = self.action_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        existing = self.current_macro.actions[idx]
        default_xy = None
        if existing.params.get("x") is not None and existing.params.get("y") is not None:
            default_xy = (existing.params["x"], existing.params["y"])
        elif self.current_macro.trigger.region:
            rx, ry, rw, rh = self.current_macro.trigger.region
            default_xy = (rx + rw // 2, ry + rh // 2)
        dlg = ActionEditorDialog(
            self, default_xy=default_xy, existing_action=existing,
            macro_template_path=self.current_macro.trigger.template_path or "",
            window_origin=self._window_origin(),
        )
        self.wait_window(dlg)
        if dlg.result:
            self._push_undo()
            self.current_macro.actions[idx] = dlg.result
            self._refresh_action_list()
            self.action_listbox.selection_set(idx)
            self._mark_dirty(True)

    def _remove_action(self):
        if not self.current_macro:
            return
        sel = self.action_listbox.curselection()
        if not sel:
            return
        self._push_undo()
        del self.current_macro.actions[sel[0]]
        self._refresh_action_list()
        self._mark_dirty(True)

    def _move_action(self, delta: int):
        if not self.current_macro:
            return
        sel = self.action_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        new_idx = idx + delta
        acts = self.current_macro.actions
        if 0 <= new_idx < len(acts):
            self._push_undo()
            acts[idx], acts[new_idx] = acts[new_idx], acts[idx]
            self._refresh_action_list()
            self.action_listbox.selection_set(new_idx)
            self._mark_dirty(True)

    def _duplicate_action(self):
        if not self.current_macro:
            return
        sel = self.action_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        self._push_undo()
        clone = copy.deepcopy(self.current_macro.actions[idx])
        self.current_macro.actions.insert(idx + 1, clone)
        self._refresh_action_list()
        self.action_listbox.selection_set(idx + 1)
        self._mark_dirty(True)

    def _copy_action(self):
        if not self.current_macro:
            return
        sel = self.action_listbox.curselection()
        if not sel:
            return
        self._action_clipboard = copy.deepcopy(self.current_macro.actions[sel[0]])
        self.log("Action copied.")

    def _paste_action(self):
        if not self.current_macro or self._action_clipboard is None:
            return
        self._push_undo()
        sel = self.action_listbox.curselection()
        pos = (sel[0] + 1) if sel else len(self.current_macro.actions)
        self.current_macro.actions.insert(pos, copy.deepcopy(self._action_clipboard))
        self._refresh_action_list()
        self.action_listbox.selection_set(pos)
        self._mark_dirty(True)

    # -------------------------------------------------------------- Running
    def _toggle_selected(self):
        if not self.current_macro:
            return
        if not self._sync_form_to_macro():
            return
        if not self.current_macro.enabled:
            self.current_macro.enabled = True
        self.manager.toggle(self.current_macro)
        self._refresh_macro_list()

    def _run_once_selected(self):
        if not self.current_macro:
            return
        if not self._sync_form_to_macro():
            return
        self.manager.run_once(self.current_macro)
        self.log(f"Run-once started for '{self.current_macro.name}'.")

    def _start_all(self):
        issues = []
        for m in self.macros:
            if m.enabled:
                issues.extend(f"{m.name}: {i}" for i in self._health_issues(m))
        if issues:
            dlg = HealthDialog(self, "Pre-Run Health Check", issues)
            self.wait_window(dlg)
            if not messagebox.askyesno("Proceed?", "Issues were found. Start all enabled macros anyway?", parent=self):
                return
        self.manager.start_all(self.macros)
        self._refresh_macro_list()
        self.log("Start all enabled macros.")

    def _stop_all(self):
        self.manager.stop_all()
        self._paused_all = False
        self._refresh_macro_list()
        self.log("Stopped all macros.")

    def _toggle_pause_all(self):
        self._paused_all = not self._paused_all
        if self._paused_all:
            self.manager.pause_all()
            self.log("Paused all macros.")
        else:
            self.manager.resume_all()
            self.log("Resumed all macros.")

    def _test_match(self):
        if not self.current_macro:
            return
        if not self._sync_form_to_macro(silent=True):
            return
        result = test_macro_match(self.current_macro)
        MatchPreviewDialog(self, f"Test Match - {self.current_macro.name}", result)

    # --------------------------------------------------------- Health/Assets
    def _health_issues(self, macro: Macro) -> List[str]:
        issues: List[str] = []
        trig = macro.trigger
        if not macro.actions:
            issues.append("No actions configured.")
        if trig.mode in ("image", "image_absent"):
            paths = trig.all_templates()
            if not paths:
                issues.append("No template image configured.")
            for p in paths:
                if not os.path.exists(abs_path(p)):
                    issues.append(f"Missing image: {p}")
        if trig.mode in ("text", "text_absent") and not trig.target_text.strip():
            issues.append("No target text configured.")
        if trig.target_window and trig.target_window != "Full Monitor":
            if not ScreenCapture.find_hwnd(trig.target_window):
                issues.append(f"Window not found: {trig.target_window}")
            else:
                geo = ScreenCapture.window_client_geometry(trig.target_window)
                if geo is not None:
                    current = (int(geo[2]), int(geo[3]))
                    if trig.window_size and not aspect_ratio_matches(trig.window_size, current):
                        issues.append(
                            f"Window resolution changed: saved {trig.window_size[0]}x{trig.window_size[1]}, "
                            f"current {current[0]}x{current[1]} (aspect ratio differs; re-capture region)"
                        )
                elif trig.window_size:
                    issues.append("Could not read the target window client size.")
        return issues

    def _health_check(self):
        if not self.current_macro:
            return
        issues = self._health_issues(self.current_macro)
        HealthDialog(self, f"Health Check - {self.current_macro.name}", issues)

    def _cleanup_assets(self):
        if not self.current_profile:
            return
        used = {os.path.normcase(abs_path(p)) for p in iter_image_paths(self.macros)}
        folder = abs_path(profile_asset_dir(self.current_profile.name))
        if not os.path.isdir(folder):
            messagebox.showinfo("Nothing to Clean", "No asset folder for this profile yet.", parent=self)
            return
        unused = []
        for name in os.listdir(folder):
            full = os.path.join(folder, name)
            if os.path.isfile(full) and os.path.normcase(full) not in used:
                unused.append(full)
        if not unused:
            messagebox.showinfo("Nothing to Clean", "All images in this profile are in use.", parent=self)
            return
        if not messagebox.askyesno("Delete Unused Images", f"Delete {len(unused)} unused image(s)?", parent=self):
            return
        removed = 0
        for path in unused:
            try:
                os.remove(path)
                removed += 1
            except OSError:
                pass
        self.log(f"Removed {removed} unused image(s) from '{self.current_profile.name}'.")

    # ------------------------------------------------------------- Autosave
    def _schedule_autosave(self):
        secs = int(self.settings.get("autosave_seconds", 20) or 20)
        self.after(max(5, secs) * 1000, self._autosave)

    def _autosave(self):
        try:
            if self._dirty and self.current_profile:
                storage.save_recovery(self.profiles, self.current_profile.name)
        except Exception:
            pass
        self._schedule_autosave()

    # ------------------------------------------------------------ Persistence
    def _mark_dirty(self, dirty: bool = True):
        self._dirty = dirty
        suffix = " *" if self._dirty else ""
        self.title(f"Universal Macro Creator v{__version__}{suffix}")

    def _save_state(self) -> bool:
        if self.current_profile:
            self.current_profile.macros = self.macros
        storage.save_state(self.profiles, self.current_profile.name if self.current_profile else "")
        return True

    def _save_macros(self) -> bool:
        if self.current_macro and not self._sync_form_to_macro(silent=True):
            return False
        self._save_state()
        storage.clear_recovery()
        self._mark_dirty(False)
        self.log(f"Saved {len(self.profiles)} profile(s), active '{self.current_profile.name if self.current_profile else '-'}'.")
        return True

    def _load_state(self):
        try:
            profiles, active = storage.load_state()
            recovery = storage.load_recovery()
            if recovery is not None and messagebox.askyesno(
                "Recover Unsaved Changes",
                "Unsaved changes from a previous session were found. Recover them?",
                parent=self,
            ):
                profiles, active = recovery
                self._dirty = True
            elif recovery is not None:
                storage.clear_recovery()
            self.profiles = profiles
            profile = next((p for p in profiles if p.name == active), profiles[0])
            self.current_profile = profile
            self.macros = profile.macros
            self.current_macro = self.macros[0] if self.macros else None
            self._refresh_profile_list()
            self._refresh_macro_list()
            if self.current_macro:
                self._load_macro_to_form(self.current_macro)
            else:
                self._clear_form()
            self._mark_dirty(self._dirty)
            self.log(f"Loaded profile '{profile.name}' with {len(self.macros)} macro(s).")
        except Exception as exc:
            self.log(f"Failed to load profiles: {exc}")
            self.profiles = [Profile(name="Default", macros=[])]
            self.current_profile = self.profiles[0]
            self.macros = self.current_profile.macros
            self._refresh_profile_list()
            self._clear_form()

    def _on_close(self):
        if self._dirty:
            choice = messagebox.askyesnocancel(
                "Unsaved Changes",
                "You have unsaved macro changes. Would you like to save before exiting?",
                parent=self,
            )
            if choice is None:
                return
            if choice is True and not self._save_macros():
                return
            if choice is False:
                storage.clear_recovery()
        self.settings["geometry"] = self.geometry()
        settings_mod.save_settings(self.settings)
        self.hotkeys.stop()
        self.visualizer.hide()
        self.manager.stop_all()
        self.destroy()

