"""Entry point for Universal Macro Creator."""

import socket
import sys

from macro_creator.capture import set_dpi_awareness

_LOCK_PORT = 48765
_lock_socket = None


def _acquire_single_instance() -> bool:
    """Prevent multiple app instances via a localhost port lock (U12)."""
    global _lock_socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        s.bind(("127.0.0.1", _LOCK_PORT))
        s.listen(1)
        _lock_socket = s
        return True
    except OSError:
        return False


def main() -> None:
    set_dpi_awareness()
    if not _acquire_single_instance():
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showwarning(
                "Already Running",
                "Universal Macro Creator is already running.",
            )
            root.destroy()
        except Exception:
            print("Universal Macro Creator is already running.", file=sys.stderr)
        return

    from macro_creator.app import MacroApp

    app = MacroApp()
    app.mainloop()


if __name__ == "__main__":
    main()
