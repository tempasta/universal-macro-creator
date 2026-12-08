"""Runtime-generated application icon (no external asset required)."""

import tkinter as tk


def make_icon(root: tk.Misc):
    try:
        from PIL import Image, ImageDraw, ImageTk

        size = 64
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([2, 2, size - 3, size - 3], radius=14, fill=(59, 130, 246, 255))
        draw.polygon([(24, 18), (24, 46), (46, 32)], fill=(255, 255, 255, 255))
        return ImageTk.PhotoImage(img)
    except Exception:
        return None
