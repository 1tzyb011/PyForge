# Cross-platform Kivy migration

The migration branch now uses Kivy as the active application front end. The
entry point is `PyForge.py`; the original PySide6 source files remain in the
repository as reference material while the Kivy replacement is validated.
They are not part of the active dependency set or launch path.

## Migrated application workflows

- Main IDE workspace and compact-screen layout.
- Multi-file editor tabs, Python syntax highlighting, a synchronized line-number
  gutter, dirty-state markers, save/save-as and file opening.
- Project explorer, nested folders, create file/folder and refresh.
- Project creation using the shared project builder on desktop.
- Portable `.forproj` and legacy `pyforge.json` project loading.
- Desktop interpreter discovery and selection, saved project interpreter
  preferences, per-project virtualenv selection and requirements installation.
- Python script execution with streamed stdout/stderr, stdin and stop.
- Syntax diagnostics in a dedicated Problems panel.
- Startup crash logging and a Kivy event-loop freeze watchdog.
- Separate Run Console, Terminal and Problems panels.
- Multiple persistent integrated terminal sessions.
- Android app-private projects and embedded Python script execution.
- Windows, Linux and Android packaging configuration.

## Terminal architecture

POSIX desktop terminals use a real pseudo-terminal with an interactive user
shell, streamed output, terminal-size updates and Ctrl+C. The shell is
persistent across commands and each terminal tab is a separate session.

Windows uses pywinpty and the native ConPTY interface, providing terminal
input/output, resize and Ctrl+C support for interactive console applications.
A basic redirected-shell fallback remains for installations without pywinpty;
full-screen TUI support is limited in that fallback.

Android apps do not get a general-purpose OS shell. PyForge therefore exposes
its Run Console and embedded Python runner on Android instead of pretending
that a desktop shell exists. The embedded runner executes on a worker thread,
captures normal print/input calls and supports cooperative cancellation at
Python line boundaries. It is not a sandbox and cannot guarantee termination
of code blocked inside a native extension or other non-Python operation.

## Install and launch

```bash
python -m pip install -r requirements.txt
python PyForge.py
```

Android builds use Buildozer:

```bash
python -m pip install buildozer
buildozer android debug
```

## Remaining parity and validation work

- Android shared-storage import/export and runtime dependency workflow.
- Windows ConPTY support for full-screen terminal applications.
- The original Python release catalog/download workflow from the Qt interpreter manager.
- GUI debugger, breakpoints, Git operations, code completion, refactoring and
  language-server integration.
- Save-confirmation flow on application shutdown.
- Physical device tests on Windows, Linux, Android phones and external displays.
- Verified Windows portable build, Linux package and Android APK.

The migration is substantially broader than the earlier UI prototype, but it
is still alpha software and must not be described as fully tested or feature
complete until those items are addressed.


## Git and Python release catalog

The Kivy frontend includes Git operations through Dulwich, without requiring a
system Git executable. It supports repository initialization, status, staging,
unstaging, commits, branches, history and configured remote pull/push. Remote
credentials are entered for each operation and are not persisted by PyForge.

The Python release catalog reads published CPython release metadata from the
official PEPs API and opens corresponding python.org release pages. It does not
install or switch interpreter versions. Android continues to use the Python
runtime bundled inside the APK.

Phone-only Android testing instructions are in docs/ANDROID_TESTING.md.
