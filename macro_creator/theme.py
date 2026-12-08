"""Central dark theme for the Tkinter UI.

Keeps every color and ttk style in one place so the app, dialogs and future
widgets stay consistent.
"""

import ctypes
import os
import tkinter as tk
from tkinter import ttk

DARK = {
    "bg": "#11151c",
    "surface": "#1a2029",
    "surface2": "#232b36",
    "input_bg": "#0d1117",
    "border": "#303a48",
    "text": "#e6edf3",
    "muted": "#8b98a9",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_pressed": "#1d4ed8",
    "selection": "#2f4f7f",
    "success": "#34d399",
    "success_bg": "#123b2b",
    "success_fg": "#6ee7b7",
    "warning": "#fbbf24",
    "warning_bg": "#3a2d0b",
    "warning_fg": "#fcd34d",
    "armed_bg": "#102a43",
    "armed_fg": "#93c5fd",
    "danger": "#f87171",
    "tree_bg": "#161b22",
    "white": "#ffffff",
}

PALETTE = dict(DARK)

FONT = "Segoe UI"
MONO_FONT = "Consolas"


def apply_dark_theme(root: tk.Tk) -> dict:
    """Apply the dark palette to the root window and all ttk widgets."""
    PALETTE.update(DARK)
    p = PALETTE

    root.configure(bg=p["bg"])
    root.option_add("*Font", (FONT, 9))

    # Combobox dropdown is a plain tk listbox, styled through the option db.
    root.option_add("*TCombobox*Listbox.background", p["input_bg"])
    root.option_add("*TCombobox*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["white"])
    root.option_add("*TCombobox*Listbox.font", (FONT, 9))

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", background=p["bg"], foreground=p["text"], font=(FONT, 9))

    style.configure("TFrame", background=p["bg"])
    style.configure("TLabel", background=p["bg"], foreground=p["text"])
    style.configure(
        "TLabelframe",
        background=p["bg"],
        foreground=p["text"],
        bordercolor=p["border"],
        lightcolor=p["border"],
        darkcolor=p["border"],
        relief="solid",
        borderwidth=1,
    )
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["text"], font=(FONT, 9, "bold"))

    style.configure(
        "TButton",
        background=p["surface"],
        foreground=p["text"],
        bordercolor=p["border"],
        lightcolor=p["surface"],
        darkcolor=p["surface"],
        padding=(10, 5),
        relief="flat",
    )
    style.map(
        "TButton",
        background=[("pressed", p["accent_pressed"]), ("active", p["accent_hover"]), ("disabled", p["surface2"])],
        foreground=[("active", p["white"]), ("pressed", p["white"]), ("disabled", p["muted"])],
        bordercolor=[("focus", p["accent"]), ("active", p["accent"])],
        lightcolor=[("active", p["accent_hover"])],
        darkcolor=[("active", p["accent_hover"])],
    )

    style.configure(
        "TEntry",
        fieldbackground=p["input_bg"],
        background=p["input_bg"],
        foreground=p["text"],
        insertcolor=p["text"],
        bordercolor=p["border"],
        lightcolor=p["border"],
        darkcolor=p["border"],
        padding=4,
    )
    style.map(
        "TEntry",
        bordercolor=[("focus", p["accent"])],
        lightcolor=[("focus", p["accent"])],
        fieldbackground=[("disabled", p["surface2"])],
        foreground=[("disabled", p["muted"])],
    )

    style.configure(
        "TCombobox",
        fieldbackground=p["input_bg"],
        background=p["surface"],
        foreground=p["text"],
        arrowcolor=p["text"],
        bordercolor=p["border"],
        lightcolor=p["border"],
        darkcolor=p["border"],
        selectbackground=p["selection"],
        selectforeground=p["white"],
        padding=3,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", p["input_bg"]), ("disabled", p["surface2"])],
        foreground=[("readonly", p["text"]), ("disabled", p["muted"])],
        background=[("active", p["accent_hover"])],
        arrowcolor=[("active", p["white"]), ("disabled", p["muted"])],
        bordercolor=[("focus", p["accent"])],
        lightcolor=[("focus", p["accent"])],
        selectbackground=[("readonly", p["selection"])],
    )

    style.configure(
        "TCheckbutton",
        background=p["bg"],
        foreground=p["text"],
        indicatorbackground=p["input_bg"],
        indicatorforeground=p["accent"],
        indicatorrelief="flat",
    )
    style.map(
        "TCheckbutton",
        background=[("active", p["bg"])],
        foreground=[("disabled", p["muted"])],
        indicatorbackground=[("selected", p["accent"]), ("active", p["surface2"])],
        indicatorforeground=[("selected", p["white"])],
    )

    style.configure(
        "Treeview",
        background=p["tree_bg"],
        fieldbackground=p["tree_bg"],
        foreground=p["text"],
        bordercolor=p["border"],
        lightcolor=p["tree_bg"],
        darkcolor=p["tree_bg"],
        rowheight=25,
        font=(FONT, 9),
    )
    style.map(
        "Treeview",
        background=[("selected", p["selection"])],
        foreground=[("selected", p["white"])],
    )
    style.configure(
        "Treeview.Heading",
        background=p["surface2"],
        foreground=p["text"],
        bordercolor=p["border"],
        lightcolor=p["surface2"],
        darkcolor=p["surface2"],
        relief="flat",
        padding=(6, 5),
        font=(FONT, 9, "bold"),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", p["accent_hover"])],
        foreground=[("active", p["white"])],
    )

    for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(
            name,
            background=p["surface2"],
            troughcolor=p["bg"],
            bordercolor=p["bg"],
            arrowcolor=p["muted"],
            lightcolor=p["surface2"],
            darkcolor=p["surface2"],
        )
        style.map(
            name,
            background=[("active", p["accent_hover"]), ("pressed", p["accent_pressed"])],
            arrowcolor=[("active", p["white"])],
        )

    style.configure("TSeparator", background=p["border"])
    style.configure("TScrollbar", background=p["surface2"], troughcolor=p["bg"])

    return p


def style_text(widget: tk.Text, font=None) -> None:
    p = PALETTE
    widget.configure(
        bg=p["input_bg"],
        fg=p["text"],
        insertbackground=p["text"],
        selectbackground=p["selection"],
        selectforeground=p["white"],
        highlightthickness=0,
        borderwidth=0,
        relief="flat",
        padx=6,
        pady=4,
    )
    if font:
        widget.configure(font=font)


def style_listbox(widget: tk.Listbox, font=None) -> None:
    p = PALETTE
    widget.configure(
        bg=p["input_bg"],
        fg=p["text"],
        selectbackground=p["selection"],
        selectforeground=p["white"],
        highlightthickness=0,
        borderwidth=0,
        relief="flat",
        activestyle="none",
    )
    if font:
        widget.configure(font=font)


def apply_dark_titlebar(window: tk.Misc) -> None:
    """Ask DWM for a dark title bar on Windows 10/11."""
    if os.name != "nt":
        return
    try:
        window.update_idletasks()
        user32 = ctypes.windll.user32
        user32.GetParent.restype = ctypes.c_void_p
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        if not hwnd:
            return
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        value = ctypes.c_int(1)
        for attribute in (20, 19):
            if dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass
