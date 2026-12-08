"""Main Tk application: profiles, macro editing and runner control."""

import os
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from typing import List, Optional

from . import importexport, storage
from .capture import ScreenCapture
from .dialogs import ActionEditorDialog, ExportDialog, ImportDialog
from .models import Action, Macro, MacroTrigger, Profile
from .overlays import RegionSelector, ScanVisualizerOverlay
from .paths import abs_path, profile_asset_dir, rel_path
from .theme import (
    PALETTE,
    apply_dark_theme,
    apply_dark_titlebar,
    style_listbox,
    style_text,
)
from .worker import MacroRunnerManager


class MacroApp(tk.Tk):
    def __init__(self):
        super().__init__()
        apply_dark_theme(self)
        self.title("Universal Macro Creator")
        self.geometry("1040x700")

        self.profiles: List[Profile] = []
        self.current_profile: Optional[Profile] = None
        self.macros: List[Macro] = []
        self.current_macro: Optional[Macro] = None

        self.manager = MacroRunnerManager(self.log, self._on_macro_state_change)
        self.snipper = RegionSelector(self)
        self.visualizer = ScanVisualizerOverlay(
            self,
            lambda: self.macros,
            self.manager.get_state,
            self.manager.cooldown_remaining,
        )
        self.after(200, self._tick_status_ui)

        self._loading_form = False
        self._dirty = False

        self._build_ui()
        apply_dark_titlebar(self)
        self._load_state()
        self._bind_auto_sync()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    @staticmethod
    def _short_name(path: str, max_len: int = 22) -> str:
        if not path:
            return "None"
        name = os.path.basename(path)
        return name if len(name) <= max_len else f"{name[: max_len - 3]}..."

    def _tick_status_ui(self):
        if any(self.manager.is_enabled(m.name) for m in self.macros):
            self._refresh_macro_list()
            self._update_selected_indicator()
        self.after(200, self._tick_status_ui)

    def _mark_dirty(self, dirty: bool = True):
        self._dirty = dirty
        suffix = " *" if self._dirty else ""
        self.title(f"Universal Macro Creator{suffix}")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        left = ttk.Frame(self, width=310)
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
        ttk.Button(iobtns2, text="Import (Base64)", command=self._import_base64).pack(fill=tk.X, padx=1)

        ttk.Label(left, text="Macros (Double-click to Toggle)", font=("Segoe UI", 10, "bold")).pack(anchor="w")

        tree_frame = ttk.Frame(left)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=4)

        self.macro_tree = ttk.Treeview(
            tree_frame,
            columns=("status", "name", "trigger"),
            show="headings",
            selectmode="browse",
            height=14,
        )
        self.macro_tree.heading("status", text="State")
        self.macro_tree.heading("name", text="Macro Name")
        self.macro_tree.heading("trigger", text="Mode")
        self.macro_tree.column("status", width=72, anchor="center")
        self.macro_tree.column("name", width=145, anchor="w")
        self.macro_tree.column("trigger", width=65, anchor="center")

        self.macro_tree.tag_configure("running", foreground=PALETTE["success_fg"], background=PALETTE["success_bg"])
        self.macro_tree.tag_configure("armed", foreground=PALETTE["armed_fg"], background=PALETTE["armed_bg"])
        self.macro_tree.tag_configure("cooldown", foreground=PALETTE["warning_fg"], background=PALETTE["warning_bg"])
        self.macro_tree.tag_configure("stopped", foreground=PALETTE["muted"])

        self.macro_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.macro_tree.bind("<<TreeviewSelect>>", self._on_select_macro)
        self.macro_tree.bind("<Double-1>", lambda _e: self._toggle_selected())

        toggle_card = ttk.LabelFrame(left, text="Selected Macro Control", padding=6)
        toggle_card.pack(fill=tk.X, pady=(4, 6))

        self.status_indicator_lbl = tk.Label(
            toggle_card,
            text="● OFF",
            fg=PALETTE["muted"],
            bg=PALETTE["bg"],
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        )
        self.status_indicator_lbl.pack(side=tk.LEFT, padx=4)

        self.toggle_btn = ttk.Button(toggle_card, text="▶ Start Macro", command=self._toggle_selected)
        self.toggle_btn.pack(side=tk.RIGHT, padx=4)

        m_btns = ttk.Frame(left)
        m_btns.pack(fill=tk.X)
        ttk.Button(m_btns, text="New", command=self._new_macro).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(m_btns, text="Delete", command=self._delete_macro).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(m_btns, text="Save All", command=self._save_macros).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)

        viz_btns = ttk.Frame(left)
        viz_btns.pack(fill=tk.X, pady=(6, 0))
        self.viz_btn = ttk.Button(viz_btns, text="Show Scan Visualizer Overlay", command=self._toggle_visualizer)
        self.viz_btn.pack(fill=tk.X, padx=2)

        run_btns = ttk.Frame(left)
        run_btns.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(
            run_btns,
            text="Start All Macros",
            command=lambda: self.manager.start_all(self.macros),
        ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 2))
        ttk.Button(
            run_btns,
            text="Stop All Macros",
            command=self.manager.stop_all,
        ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(2, 0))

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
            trig_box, textvariable=self.mode_var, values=["image", "text", "delay"], state="readonly", width=12
        )
        mode_cb.grid(row=0, column=3, sticky="w", padx=4)
        mode_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_trigger_mode_changed())

        ttk.Label(trig_box, text="Scan Target:").grid(row=1, column=0, sticky="w", pady=4)
        self.win_var = tk.StringVar(value="Full Monitor")
        self.win_cb = ttk.Combobox(trig_box, textvariable=self.win_var, values=ScreenCapture.list_windows(), width=24)
        self.win_cb.grid(row=1, column=1, sticky="w", padx=4, pady=4)
        ttk.Button(trig_box, text="Refresh", command=self._refresh_windows).grid(row=1, column=2, sticky="w", padx=4)

        ttk.Label(trig_box, text="Input Method:").grid(row=1, column=3, sticky="w")
        self.input_method_var = tk.StringVar(value="sendmessage_activate")
        input_cb = ttk.Combobox(
            trig_box,
            textvariable=self.input_method_var,
            values=[
                "sendmessage_activate",
                "postmessage_child",
                "focus_restore_sendinput",
                "sendinput",
                "postmessage",
                "pyautogui",
            ],
            state="readonly",
            width=21,
        )
        input_cb.grid(row=1, column=4, sticky="w", padx=4)

        self.dynamic_trig_frame = ttk.Frame(trig_box)
        self.dynamic_trig_frame.grid(row=2, column=0, columnspan=5, sticky="ew", pady=4)

        self.snip_btn = ttk.Button(self.dynamic_trig_frame, text="Select Screen Region & Save Image", command=self._pick_region)
        self.region_lbl = ttk.Label(self.dynamic_trig_frame, text="Region: None | Image: None")
        self.clear_region_btn = ttk.Button(self.dynamic_trig_frame, text="Clear Region", command=self._clear_region)
        self.whole_screen_var = tk.BooleanVar(value=False)
        self.whole_screen_cb = ttk.Checkbutton(
            self.dynamic_trig_frame,
            text="Scan whole screen (ignore saved region)",
            variable=self.whole_screen_var,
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
        ttk.Checkbutton(trig_box, text="Loop Continuously", variable=self.loop_var).grid(
            row=3, column=2, sticky="w", pady=2
        )

        ttk.Label(trig_box, text="Loop Delay (s):").grid(row=3, column=3, sticky="w")
        self.loop_delay_var = tk.StringVar(value="0.5")
        ttk.Entry(trig_box, textvariable=self.loop_delay_var, width=10).grid(row=3, column=4, sticky="w", padx=4)

        self._update_trigger_fields_visibility()

        act_box = ttk.LabelFrame(right, text="Actions Sequence (Double-click an action to Edit)", padding=8)
        act_box.pack(fill=tk.BOTH, expand=True, pady=8)

        self.action_listbox = tk.Listbox(act_box, height=8)
        style_listbox(self.action_listbox, font=("Segoe UI", 9))
        self.action_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.action_listbox.bind("<Double-1>", lambda _e: self._edit_action())

        a_btns = ttk.Frame(act_box)
        a_btns.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 0))
        ttk.Button(a_btns, text="+ Add Action", command=self._add_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Edit Action", command=self._edit_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Remove", command=self._remove_action).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Move Up", command=lambda: self._move_action(-1)).pack(fill=tk.X, pady=2)
        ttk.Button(a_btns, text="Move Down", command=lambda: self._move_action(1)).pack(fill=tk.X, pady=2)

        log_box = ttk.LabelFrame(right, text="Execution Log", padding=6)
        log_box.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_box, height=6, state=tk.DISABLED)
        style_text(self.log_text, font=("Consolas", 9))
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _bind_auto_sync(self):
        for var in (
            self.name_var,
            self.win_var,
            self.input_method_var,
            self.conf_var,
            self.whole_screen_var,
            self.text_var,
            self.delay_var,
            self.cooldown_var,
            self.loop_var,
            self.loop_delay_var,
        ):
            var.trace_add("write", lambda *_args: self._on_form_var_changed())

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
        if mode == "image":
            self.snip_btn.config(text="Select Screen Region & Save Image")
            self.snip_btn.grid(row=0, column=0, sticky="w", pady=2)
            self.clear_region_btn.grid(row=0, column=1, sticky="w", padx=4, pady=2)
            self.whole_screen_cb.grid(row=0, column=2, columnspan=3, sticky="w", padx=8, pady=2)

            self.region_lbl.config(wraplength=620)
            self.region_lbl.grid(row=1, column=0, columnspan=5, sticky="w", padx=2, pady=(0, 3))

            self.conf_lbl.grid(row=2, column=0, sticky="w", pady=3)
            self.conf_entry.grid(row=2, column=1, sticky="w", padx=4, pady=3)
        elif mode == "text":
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

    def log(self, msg: str):
        def _append():
            self.log_text.configure(state=tk.NORMAL)
            self.log_text.insert(tk.END, f"[{time.strftime('%H:%M:%S')}] {msg}\n")
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)
        self.after(0, _append)

    def _on_macro_state_change(self, _macro_name: str, _executing: bool):
        def _update():
            self._refresh_macro_list()
            self._update_selected_indicator()
        self.after(0, _update)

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

        for item in self.macro_tree.get_children():
            self.macro_tree.delete(item)

        for idx, m in enumerate(self.macros):
            state = self.manager.get_state(m.name)
            cd = self.manager.cooldown_remaining(m.name)

            if state == "RUN":
                state_txt = "● RUN"
                tag = "running"
            elif state == "CD":
                state_txt = f"⏳ CD {cd:.1f}s"
                tag = "cooldown"
            elif state == "ON":
                state_txt = "● ON"
                tag = "armed"
            else:
                state_txt = "○ OFF"
                tag = "stopped"
            self.macro_tree.insert("", tk.END, iid=str(idx), values=(state_txt, m.name, m.trigger.mode), tags=(tag,))

        if selected_idx is not None and self.macro_tree.exists(str(selected_idx)):
            self.macro_tree.selection_set(str(selected_idx))

    def _refresh_action_list(self):
        self.action_listbox.delete(0, tk.END)
        if not self.current_macro:
            return
        for i, a in enumerate(self.current_macro.actions, start=1):
            self.action_listbox.insert(tk.END, f"{i}. {a.summary()}")

    # ------------------------------------------------------------ Profiles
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
        self.current_profile.name = new
        self._save_state()
        self._refresh_profile_list()
        self.log(f"Renamed profile '{old}' -> '{new}'.")

    def _delete_profile(self):
        if not self.current_profile:
            return
        name = self.current_profile.name
        if not messagebox.askyesno("Delete Profile", f"Delete profile '{name}' and its macros?", parent=self):
            return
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
            self.input_method_var.set("sendmessage_activate")
            self.cooldown_var.set("2.0")
            self.conf_var.set("0.85")
            self.whole_screen_var.set(False)
            self.text_var.set("")
            self.delay_var.set("1.0")
            self.loop_var.set(True)
            self.loop_delay_var.set("0.5")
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
        if not dlg.result:
            return
        try:
            payload = importexport.decode_import(dlg.result)
        except Exception as exc:
            messagebox.showerror("Invalid Import", f"Could not decode import string:\n{exc}", parent=self)
            return

        kind = payload.get("type")
        if kind == "profile":
            name = importexport.unique_profile_name(
                payload.get("name") or "Imported Profile",
                [p.name for p in self.profiles],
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
        if not name:
            return
        m = Macro(name=name.strip(), trigger=MacroTrigger(mode="image"))
        self.macros.append(m)
        self.current_macro = m
        self._refresh_macro_list()
        self._load_macro_to_form(m)
        self._update_selected_indicator()
        self._mark_dirty(True)

    def _delete_macro(self):
        if not self.current_macro:
            return
        self.manager.stop(self.current_macro.name)
        self.macros.remove(self.current_macro)
        self.current_macro = self.macros[0] if self.macros else None
        self._refresh_macro_list()
        if self.current_macro:
            self._load_macro_to_form(self.current_macro)
        else:
            self._clear_form()
        self._update_selected_indicator()
        self._mark_dirty(True)

    def _on_select_macro(self, _event):
        sel = self.macro_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.macros):
            self.current_macro = self.macros[idx]
            self._load_macro_to_form(self.current_macro)
            self._update_selected_indicator()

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
        m.trigger.target_window = self.win_var.get()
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
        if not silent:
            self.log(f"Updated settings for '{m.name}'.")
        return True

    def _clear_region(self):
        if not self.current_macro:
            return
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
        res = self.snipper.snip(
            save_prefix=self.current_macro.name.replace(" ", "_"),
            save_dir=save_dir,
        )
        if res:
            rect, path = res
            self.current_macro.trigger.region = rect
            self.current_macro.trigger.template_path = rel_path(path)
            self._load_macro_to_form(self.current_macro)
            self._mark_dirty(True)
            self.log(f"Captured region {rect} -> {rel_path(path)}")

    def _add_action(self):
        if not self.current_macro:
            return
        default_xy = None
        if self.current_macro.trigger.region:
            rx, ry, rw, rh = self.current_macro.trigger.region
            default_xy = (rx + rw // 2, ry + rh // 2)
        tpl_path = self.current_macro.trigger.template_path
        dlg = ActionEditorDialog(
            self,
            default_xy=default_xy,
            existing_action=None,
            macro_template_path=tpl_path,
        )
        self.wait_window(dlg)
        if dlg.result:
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

        tpl_path = self.current_macro.trigger.template_path or ""
        dlg = ActionEditorDialog(
            self,
            default_xy=default_xy,
            existing_action=existing,
            macro_template_path=tpl_path,
        )
        self.wait_window(dlg)
        if dlg.result:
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
            acts[idx], acts[new_idx] = acts[new_idx], acts[idx]
            self._refresh_action_list()
            self.action_listbox.selection_set(new_idx)
            self._mark_dirty(True)

    def _toggle_selected(self):
        if not self.current_macro:
            return
        if not self._sync_form_to_macro():
            return
        self.manager.toggle(self.current_macro)

    # ------------------------------------------------------------- Persistence
    def _save_state(self) -> bool:
        if self.current_profile:
            self.current_profile.macros = self.macros
        storage.save_state(self.profiles, self.current_profile.name if self.current_profile else "")
        return True

    def _save_macros(self) -> bool:
        if self.current_macro and not self._sync_form_to_macro(silent=True):
            return False
        self._save_state()
        self._mark_dirty(False)
        self.log(f"Saved {len(self.profiles)} profile(s), active '{self.current_profile.name if self.current_profile else '-'}'.")
        return True

    def _load_state(self):
        try:
            profiles, active = storage.load_state()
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
            self._mark_dirty(False)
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

        self.visualizer.hide()
        self.manager.stop_all()
        self.destroy()
