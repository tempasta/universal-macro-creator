"""Tk dialogs: action editor, import and export panels."""

import os
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from typing import Any, Dict, List, Optional, Tuple

from .models import Action
from .overlays import PointPicker
from .theme import PALETTE, apply_dark_titlebar, style_text


class ActionEditorDialog(tk.Toplevel):
    def __init__(
        self,
        parent,
        default_xy: Optional[Tuple[int, int]] = None,
        existing_action: Optional[Action] = None,
        macro_template_path: str = "",
    ):
        super().__init__(parent)
        self.configure(bg=PALETTE["bg"])
        self.title("Edit Macro Action" if existing_action else "Add Macro Action")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.result: Optional[Action] = None
        self.existing_action = existing_action
        self.macro_template_path = macro_template_path or ""

        dx = default_xy[0] if default_xy else 500
        dy = default_xy[1] if default_xy else 500
        existing_params = existing_action.params if existing_action else {}

        if existing_action:
            if existing_params.get("x") is not None:
                dx = existing_params["x"]
            if existing_params.get("y") is not None:
                dy = existing_params["y"]

        ttk.Label(self, text="Action Type:").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        initial_type = existing_action.type if existing_action else "mouse_click"
        self.type_var = tk.StringVar(value=initial_type)
        type_cb = ttk.Combobox(
            self,
            textvariable=self.type_var,
            state="readonly",
            values=["mouse_click", "mouse_move", "mouse_down", "mouse_up", "key_press", "key_write", "wait"],
        )
        type_cb.grid(row=0, column=1, padx=8, pady=6)
        type_cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_fields())

        self.fields_frame = ttk.Frame(self)
        self.fields_frame.grid(row=1, column=0, columnspan=2, padx=8, pady=4, sticky="ew")

        self.entries: Dict[str, tk.Entry] = {}
        self.combos: Dict[str, ttk.Combobox] = {}
        self._defaults = {"x": str(dx), "y": str(dy)}
        self._use_macro_image_var = tk.BooleanVar(
            value=bool(existing_params.get("use_macro_image") or existing_params.get("scan_image"))
        )

        self._refresh_fields(populate_existing=True)

        btn_frame = ttk.Frame(self)
        btn_frame.grid(row=2, column=0, columnspan=2, pady=10)
        ttk.Button(btn_frame, text="Save Action", command=self._save).pack(side=tk.LEFT, padx=6)
        ttk.Button(btn_frame, text="Cancel", command=self.destroy).pack(side=tk.LEFT, padx=6)

        apply_dark_titlebar(self)

    def _clear_fields(self):
        for w in self.fields_frame.winfo_children():
            w.destroy()
        self.entries.clear()
        self.combos.clear()

    def _add_entry(self, row: int, label: str, key: str, default: str, width: int = 22):
        ttk.Label(self.fields_frame, text=label).grid(row=row, column=0, sticky="w", pady=3)
        ent = ttk.Entry(self.fields_frame, width=width)
        ent.insert(0, default)
        ent.grid(row=row, column=1, padx=6, pady=3, sticky="w")
        self.entries[key] = ent
        return ent

    def _add_combo(self, row: int, label: str, key: str, values: List[str], default: str):
        ttk.Label(self.fields_frame, text=label).grid(row=row, column=0, sticky="w", pady=3)
        cb = ttk.Combobox(self.fields_frame, values=values, state="readonly", width=19)
        cb.set(default)
        cb.grid(row=row, column=1, padx=6, pady=3, sticky="w")
        self.combos[key] = cb
        return cb

    def _pick_screen_pos(self):
        picker = PointPicker(self)
        xy = picker.pick()
        if self.winfo_exists():
            self.deiconify()
            self.lift()
            self.grab_set()
        if xy:
            px, py = xy
            self._defaults["x"] = str(px)
            self._defaults["y"] = str(py)
            if "x" in self.entries:
                self.entries["x"].delete(0, tk.END)
                self.entries["x"].insert(0, str(px))
            if "y" in self.entries:
                self.entries["y"].delete(0, tk.END)
                self.entries["y"].insert(0, str(py))

    def _refresh_fields(self, populate_existing: bool = False):
        self._clear_fields()
        t = self.type_var.get()
        p = (
            self.existing_action.params
            if (populate_existing and self.existing_action and self.existing_action.type == t)
            else {}
        )

        if t in ("mouse_click", "mouse_move", "mouse_down", "mouse_up"):
            x_val = "" if ("x" in p and p["x"] is None) else str(p.get("x", self._defaults["x"]))
            y_val = "" if ("y" in p and p["y"] is None) else str(p.get("y", self._defaults["y"]))
            self._add_entry(0, "X (blank = matched pos):", "x", x_val)
            self._add_entry(1, "Y (blank = matched pos):", "y", y_val)

            ttk.Button(
                self.fields_frame,
                text="Select Position from Screen",
                command=self._pick_screen_pos,
            ).grid(row=2, column=0, columnspan=2, sticky="ew", pady=4)

            next_row = 3
            if t != "mouse_move":
                self._add_combo(next_row, "Button:", "button", ["left", "right", "middle"], str(p.get("button", "left")))
                next_row += 1
            if t == "mouse_click":
                self._add_entry(next_row, "Clicks:", "clicks", str(p.get("clicks", 1)))
                next_row += 1
            elif t == "mouse_move":
                self._add_entry(next_row, "Duration (sec):", "duration", str(p.get("duration", 0.15)))
                next_row += 1

            sep = ttk.Separator(self.fields_frame, orient=tk.HORIZONTAL)
            sep.grid(row=next_row, column=0, columnspan=2, sticky="ew", pady=6)
            next_row += 1

            ttk.Checkbutton(
                self.fields_frame,
                text="Scan current macro's image on screen",
                variable=self._use_macro_image_var,
            ).grid(row=next_row, column=0, columnspan=2, sticky="w", pady=2)
            next_row += 1

            macro_img_label = os.path.basename(self.macro_template_path) if self.macro_template_path else "None set on macro"
            ttk.Label(self.fields_frame, text=f"Macro Image: {macro_img_label}").grid(
                row=next_row, column=0, columnspan=2, sticky="w", pady=2
            )
            next_row += 1

            self._add_entry(next_row, "Confidence (0-1):", "scan_confidence", str(p.get("scan_confidence", 0.85)))
            next_row += 1
            self._add_entry(next_row, "Offset X:", "offset_x", str(p.get("offset_x", 0)))
            next_row += 1
            self._add_entry(next_row, "Offset Y:", "offset_y", str(p.get("offset_y", 0)))

        elif t == "key_press":
            self._add_entry(0, "Key name (e.g. enter, tab, p):", "key", str(p.get("key", "enter")))
        elif t == "key_write":
            self._add_entry(0, "Text to type:", "text", str(p.get("text", "")))
            self._add_entry(1, "Char delay (sec):", "interval", str(p.get("interval", 0.02)))
        elif t == "wait":
            self._add_entry(0, "Wait seconds:", "seconds", str(p.get("seconds", 1.0)))

    def _save(self):
        t = self.type_var.get()
        params: Dict[str, Any] = {}
        try:
            for k, ent in self.entries.items():
                val = ent.get().strip()
                if k in ("x", "y"):
                    params[k] = int(val) if val != "" else None
                elif k in ("clicks", "offset_x", "offset_y"):
                    params[k] = int(val) if val != "" else 0
                elif k in ("duration", "interval", "seconds", "scan_confidence"):
                    params[k] = float(val) if val != "" else 0.0
                else:
                    params[k] = ent.get()
            for k, cb in self.combos.items():
                params[k] = cb.get()
        except ValueError:
            messagebox.showerror("Invalid Input", "Please enter valid numbers for numeric fields.", parent=self)
            return

        if t in ("mouse_click", "mouse_move", "mouse_down", "mouse_up"):
            if self._use_macro_image_var.get():
                params["use_macro_image"] = True
            else:
                params.pop("use_macro_image", None)

        self.result = Action(type=t, params=params)
        self.destroy()


class ImportDialog(tk.Toplevel):
    """Paste panel for a Base64 import string."""

    def __init__(self, parent):
        super().__init__(parent)
        self.configure(bg=PALETTE["bg"])
        self.title("Import Profile / Macro")
        self.geometry("640x360")
        self.transient(parent)
        self.grab_set()
        self.result: Optional[str] = None

        ttk.Label(
            self,
            text="Paste an exported Base64 string (profile or single macro):",
        ).pack(anchor="w", padx=10, pady=(10, 4))

        self.text = tk.Text(self, wrap=tk.CHAR, height=12)
        style_text(self.text, font=("Consolas", 9))
        self.text.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)

        btns = ttk.Frame(self)
        btns.pack(fill=tk.X, padx=10, pady=10)
        ttk.Button(btns, text="Import", command=self._ok).pack(side=tk.RIGHT, padx=4)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side=tk.RIGHT, padx=4)

        apply_dark_titlebar(self)

    def _ok(self):
        value = self.text.get("1.0", tk.END).strip()
        if not value:
            messagebox.showwarning("Empty", "Paste a Base64 import string first.", parent=self)
            return
        self.result = value
        self.destroy()


class ExportDialog(tk.Toplevel):
    """Shows the Base64 export with copy / save options."""

    def __init__(self, parent, title: str, content: str):
        super().__init__(parent)
        self.configure(bg=PALETTE["bg"])
        self.title(title)
        self.geometry("760x420")
        self.transient(parent)
        self.grab_set()
        self._content = content

        ttk.Label(
            self,
            text="Copy this string, or save it to a .txt file. It contains all used images.",
        ).pack(anchor="w", padx=10, pady=(10, 4))

        self.text = tk.Text(self, wrap=tk.CHAR, height=16)
        style_text(self.text, font=("Consolas", 9))
        self.text.insert("1.0", content)
        self.text.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)

        btns = ttk.Frame(self)
        btns.pack(fill=tk.X, padx=10, pady=10)
        ttk.Button(btns, text="Copy to Clipboard", command=self._copy).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Save to File...", command=self._save_file).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side=tk.RIGHT, padx=4)

        apply_dark_titlebar(self)

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self._content)
        self.update()

    def _save_file(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save Export",
            defaultextension=".txt",
            filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self._content)
