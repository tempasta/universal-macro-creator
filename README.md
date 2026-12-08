# Universal Macro Creator

A Windows desktop tool for building **screen-detection macros** without writing
code. Create a macro, capture a template image from any window (or the whole
monitor), then attach a sequence of mouse/keyboard actions that run whenever
that image (or text) is found on screen.

Built with Python, Tkinter, OpenCV and pywin32.

## Features

- **Image, text or delay triggers** – start a macro when a template appears,
  when OCR finds text, or after a fixed delay.
- **Action sequences** – mouse move/click/down/up, key press, text typing and
  waits, including "click on the macro's image" with offsets.
- **Multiple input methods** – foreground `sendinput`, background
  `SendMessage`/`PostMessage` (works on many games/apps without focus), and
  `pyautogui` fallback.
- **Profiles** – each profile holds its own macros and its own set of captured
  images (e.g. one profile per game).
- **Scan visualizer overlay** – highlights each macro's scan region and live
  state on top of the screen.
- **Import / export** – share a whole profile or a single macro, including all
  used images, as one Base64 string.
- **Per-macro loop, cooldown, confidence and polling controls.**

## Requirements

- Windows 10/11 (the background input methods and window capture use Win32).
- Python 3.10+ (3.11 recommended).
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) on `PATH` if
  you want to use **text** triggers.

## Install & run

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

On first launch the app creates a `data/` folder next to `main.py`:

```
data/
  profiles.json        # profiles + macros
  assets/<profile>/    # captured template images
```

If an old single-file `macros.json` (and `macro_assets/`) is found, it is
automatically migrated into a **Limbus Company** profile. `data/` is
git-ignored, so your personal profiles and screenshots are never published.

## Usage

1. Pick or create a **profile** in the top-left panel.
2. Press **New** under the macro list to add a macro.
3. Choose a trigger type:
   - **image** – click *Select Screen Region & Save Image* and drag a box
     around the thing to detect.
   - **text** – type the text Tesseract should find.
   - **delay** – just wait a number of seconds.
4. Add actions with **+ Add Action** (double-click to edit).
5. Select the scan target window (or *Full Monitor*), tweak cooldown/loop.
6. Double-click the macro in the list (or press **Start Macro**) to arm it.

The execution log at the bottom shows each cycle and action.

## Profiles & sharing

- **Export Profile / Export Macro** opens a panel with a Base64 string. It
  embeds the macros *and* every referenced image, so the receiver does not
  need the original PNG files. Use *Copy to Clipboard* or *Save to File...*.
- **Import (Base64)** accepts that string and recreates the profile or macro,
  writing the images into the correct profile asset folder. Name clashes get
  a numbered suffix.

The string is `UMC1:` + zlib-compressed JSON + Base64. It is safe to send over
chat or store in a text file.

## Project structure

```
main.py                       # entry point
macro_creator/
  app.py                      # Tk application and profile UI
  models.py                   # Action / MacroTrigger / Macro / Profile
  storage.py                  # profiles.json load/save + legacy migration
  importexport.py             # Base64 profile/macro import-export
  capture.py                  # screen/window capture + template matching
  input_dispatchers.py        # SendInput and background message input
  worker.py                   # MacroWorker / MacroRunnerManager
  overlays.py                 # region snipper, point picker, scan overlay
  dialogs.py                  # action editor, import/export dialogs
  paths.py                    # data locations and path helpers
```

## Building a Windows executable

Local build with [Nuitka](https://nuitka.net/):

```powershell
pip install nuitka ordered-set zstandard
python -m nuitka --standalone --onefile --enable-plugin=tk-inter ^
  --windows-console-mode=disable --output-dir=build ^
  --output-filename=UniversalMacroCreator.exe main.py
```

Or push to GitHub — `.github/workflows/build-windows.yml` builds the exe with
Nuitka on `windows-latest` and uploads it as an artifact (and attaches it to a
release when you push a `v*` tag).

## Notes

- `pyautogui.FAILSAFE = True`: move the mouse to a screen corner to abort a
  runaway `pyautogui` action. Stop macros from the app when possible.
- Template matching is scale-sensitive; capture images at the resolution you
  will run the macro at.
- Use macros responsibly and in line with the terms of service of any game or
  application you automate.

## License

MIT – see [LICENSE](LICENSE).
