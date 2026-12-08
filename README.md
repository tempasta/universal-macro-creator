<div align="center">

# Universal Macro Creator

### Point. Capture. Automate.

A friendly Windows app for building screen-detection macros without writing a line of code.
Capture a button, a dialog, or a whole screen region, then tell the app what to click and type
whenever that thing shows up again.

[![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge)](LICENSE)
[![OpenCV](https://img.shields.io/badge/OpenCV-4.x-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)](https://opencv.org/)
[![Tkinter](https://img.shields.io/badge/UI-Tkinter-FF6F00?style=for-the-badge)](https://docs.python.org/3/library/tkinter.html)

<img src="docs/images/main-window.png" alt="Universal Macro Creator main window" width="900">

<sub>The main window with a profile loaded, macros listed, and the execution log running.</sub>

</div>

---

## What it does

Some games and apps love making you repeat the same clicks. Universal Macro Creator watches
your screen for a picture or a piece of text, and when it finds a match, it runs a small
sequence of mouse and keyboard actions for you.

You do not need to script anything. Pick a trigger, drag a box around the thing you care about,
add a few actions, and press start. That is the whole loop.

## Features

### 1. Triggers that fit the job

Start a macro when a template image appears, when OCR spots some text, or after a fixed delay.
You can scan the full monitor, one window, or just the region you saved. Confidence and polling
controls are right there when you need them.

<p align="center">
  <img src="docs/images/trigger-config.png" alt="Trigger, loop, and input configuration panel" width="760">
</p>
<p align="center"><sub>Image trigger settings with a saved region and confidence value.</sub></p>

### 2. Action sequences you can read

Build a list of mouse moves, clicks, button holds, key presses, typed text, and waits. Use the
macro's own image as a click target, with optional offsets, so the same action follows the
button around the screen.

<p align="center">
  <img src="docs/images/actions-editor.png" alt="Add or edit macro action dialog" width="760">
</p>
<p align="center"><sub>Editing a mouse click action, including the image-scan option.</sub></p>

### 3. Input methods for stubborn apps

Send real hardware input, post messages straight to a window in the background, or fall back to
PyAutoGUI. Some games only respond to one method, so you can switch without rebuilding the macro.

<p align="center">
  <img src="docs/images/input-methods.png" alt="Input method dropdown showing all available options" width="760">
</p>
<p align="center"><sub>The input method dropdown with every supported option.</sub></p>

### 4. Profiles keep everything tidy

Each profile has its own macros and its own folder of captured images. Keep one profile per
game or per workflow and switch between them from the dropdown. New, rename, and delete are all
one click away.

<p align="center">
  <img src="docs/images/profiles.png" alt="Profile panel and macro list" width="760">
</p>
<p align="center"><sub>The profile panel above the macro list.</sub></p>

### 5. See exactly what the app sees

The scan visualizer draws each macro's scan area on top of your screen. Running macros glow
green, cooldowns turn yellow, and idle macros stay gray. Handy for fixing a region that is a
few pixels off.

<p align="center">
  <img src="docs/images/scan-overlay.png" alt="Scan visualizer overlay drawn over a game window" width="900">
</p>
<p align="center"><sub>The overlay showing scan boxes and live macro states.</sub></p>

### 6. Share a profile or a macro as one string

Export a whole profile or a single macro to a Base64 string. Every image it uses is packed
inside, so the person importing it does not need your PNG files. Copy it into chat, save it to
a text file, or paste it back through the Import button.

<p align="center">
  <img src="docs/images/import-export.png" alt="Export dialog showing a Base64 string" width="760">
</p>
<p align="center"><sub>The export dialog with copy and save options.</sub></p>

### 7. Watch it run in the execution log

The log shows every trigger hit, action, cooldown, and stop. When something does not fire the
way you expected, the answer is usually in here.

<p align="center">
  <img src="docs/images/execution-log.png" alt="Execution log showing running macro output" width="760">
</p>
<p align="center"><sub>Live output from a few macros while they run.</sub></p>

### 8. Easy on the eyes

The whole app runs on a dark theme, including dialogs and the Windows title bar. Nothing
blinding when you are automating late at night.

## Requirements

- Windows 10 or 11. The background input and window capture features use Win32.
- Python 3.10 or newer. Python 3.11 is recommended.
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) on your `PATH` if you want text triggers.

## Install and run

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

The first launch creates a `data` folder next to `main.py`:

```text
data/
  profiles.json        # your profiles and macros
  assets/<profile>/    # captured template images
```

If an older `macros.json` file is sitting in the project folder, the app converts it into a
**Limbus Company** profile automatically. The `data` folder is git-ignored, so your personal
profiles and screenshots never end up in the repository.

## How to use it

1. Pick or create a **profile** in the top left panel.
2. Press **New** under the macro list to add a macro.
3. Choose a trigger:
   - **image**: click *Select Screen Region & Save Image* and drag a box around the thing to detect.
   - **text**: type the text Tesseract should look for.
   - **delay**: just wait a set number of seconds.
4. Add actions with **+ Add Action**. Double-click any action to edit it.
5. Choose the scan target window, or leave it on *Full Monitor*.
6. Double-click the macro in the list, or press **Start Macro**, to arm it.

The execution log at the bottom tells you what happened.

## Sharing profiles and macros

- **Export Profile** and **Export Macro** open a panel with a Base64 string. It contains the
  macros plus every referenced image.
- **Import (Base64)** accepts that string, writes the images into the right profile folder, and
  adds the profile or macro. If a name already exists, it gets a numbered suffix.

The string is `UMC1:` followed by zlib-compressed JSON encoded as Base64. It is safe to paste
into chat or save as a text file.

## Project layout

```text
main.py                       # entry point
macro_creator/
  app.py                      # Tk application and profile UI
  models.py                   # Action, MacroTrigger, Macro, Profile
  storage.py                  # profiles.json load/save and legacy migration
  importexport.py             # Base64 profile and macro import/export
  capture.py                  # screen and window capture plus template matching
  input_dispatchers.py        # SendInput and background message input
  worker.py                   # MacroWorker and MacroRunnerManager
  overlays.py                 # region snipper, point picker, scan overlay
  dialogs.py                  # action editor, import and export dialogs
  paths.py                    # data locations and path helpers
docs/images/                  # README screenshots
```

## Build a Windows executable

Local build with [Nuitka](https://nuitka.net/):

```powershell
pip install nuitka ordered-set zstandard
python -m nuitka --standalone --onefile --enable-plugin=tk-inter ^
  --windows-console-mode=disable --output-dir=build ^
  --output-filename=UniversalMacroCreator.exe main.py
```

Or just push to GitHub. The workflow in `.github/workflows/build-windows.yml` builds the exe
on `windows-latest`, uploads it as an artifact, and attaches it to a release when you push a
`v*` tag.

## Good to know

- `pyautogui.FAILSAFE` is on. Move the mouse to a screen corner to abort a runaway PyAutoGUI action.
- Template matching is scale-sensitive. Capture images at the resolution you plan to run at.
- Use macros responsibly and follow the rules of any game or app you automate.

## License

MIT. See [LICENSE](LICENSE).
