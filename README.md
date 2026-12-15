# PyForge

PyForge is a lightweight Python IDE built with Python and Kivy. The shared
front end is designed for Windows, Linux and Android, with layouts that adapt
to compact screens and larger desktop or external displays.

> **Alpha software.** This is an active migration from the original PySide6
> interface. Some workflows are still incomplete, and desktop and Android
> builds need broader device testing.

## Current workspace

- Multi-file editor tabs with Python syntax highlighting and a synchronized line-number gutter.
- Project explorer with nested folders, file creation and refresh.
- Create/open/save projects and scripts, using the portable `.forproj`
  manifest format. Existing `pyforge.json` projects are also recognised.
- Installed Python interpreter discovery and selection, saved project-level
  interpreter preferences, and optional `.venv` creation on desktop.
- Run and stop Python scripts with streamed stdout, stderr and stdin.
- Run Console, Terminal and Problems panels.
- Persistent terminal sessions using a real PTY on POSIX desktop systems.
- Android project creation and Python execution using the interpreter bundled
  into the app.

## Desktop setup

Use Python 3.10 or newer, then:

```bash
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows PowerShell
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python PyForge.py
```

To build the Windows portable folder, run the **Build PyForge for Windows**
GitHub Actions workflow or package locally with PyInstaller.

On Debian/Ubuntu-based Linux, `bash build.sh` creates a PyInstaller folder and
a `.deb` package. The script uses `apt` and `dpkg`, so it is not an Arch
Linux build script.

## Android build

Build Android packages on Linux with Buildozer and its Android SDK/NDK
toolchain:

```bash
python -m pip install buildozer
buildozer android debug
```

Projects are stored in the app-private directory. Android's system shell is
not exposed inside the app, so the desktop Terminal panel is unavailable on
Android. Python scripts run on a worker thread through the embedded runtime.

## Terminal behavior

On Linux and other POSIX desktops, each terminal tab owns a persistent shell
attached to a pseudo-terminal. On Windows, PyForge uses pywinpty with the
native ConPTY interface when available. Both backends support interactive
shell sessions, terminal resizing, streamed output, command history and
Ctrl+C. Multiple terminal tabs keep independent shells and working directories.
A redirected-shell fallback exists for custom Windows installations that
omit pywinpty, but that fallback does not support full-screen terminal apps.

## Known limitations

- Android script execution is not a security sandbox. It runs in the app's
  embedded Python interpreter, can import only modules available in the APK,
  and cannot be hard-killed like a separate OS process.
- Android shared-storage import/export and runtime package installation are
  not implemented yet.
- Windows ConPTY support depends on the Windows version and the pywinpty runtime.
- The original Qt interpreter-release download/catalog workflow has not yet
  been ported; the Kivy manager currently discovers and selects installed Python versions.
- Debugger, Git UI, breakpoints, refactoring, code completion and full language
  server support are not implemented.
- External-display behavior, Android APK builds and Windows/Linux release
  bundles still require broader testing.

## Contributing

Bug reports, testing and focused pull requests are welcome. Please include
your operating system, Python version and the steps needed to reproduce a bug.


## Git and Python releases

The Kivy UI includes local Git status, staging, commits, branches and history,
plus configured remote pull/push through Dulwich. The Python release catalog
shows official published CPython releases and opens their python.org pages.
The catalog does not install Python itself.

## Android testing

Android debug APKs are built by GitHub Actions. You can download and install
the artifact directly from your phone. Follow
[docs/ANDROID_TESTING.md](docs/ANDROID_TESTING.md).
