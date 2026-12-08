"""Entry point for Universal Macro Creator."""

from macro_creator.app import MacroApp


def main() -> None:
    app = MacroApp()
    app.mainloop()


if __name__ == "__main__":
    main()
