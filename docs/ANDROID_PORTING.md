# Android porting status

PyForge currently targets desktop operating systems. The existing application is
built around Qt Widgets and desktop Python interpreter management, so an Android
package is **not** produced by the current Windows or Linux workflows.

## What needs to change before an Android release

- Use a supported Qt for Android / PySide6 Android deployment toolchain and
  matching Android SDK, NDK, Java, and Qt components. A normal desktop
  `pip install PySide6` environment is not an Android build environment.
- Replace desktop interpreter discovery and virtual-environment creation.
  Android apps cannot assume that `python`, `python3`, or the Windows
  `py` launcher is available as a system executable.
- Audit subprocess and QProcess usage. Script execution must use an Android-
  compatible embedded Python runtime and a controlled execution environment.
- Replace desktop-only file dialogs and filesystem assumptions with Android
  document-picker / content-URI handling where appropriate.
- Design touch-sized controls, navigation, keyboard handling, and safe-area
  behavior. A narrow desktop layout is only an intermediate step, not a
  complete mobile UX.
- Test on actual Android devices and on a phone connected to an external
  display. Qt should size the window to the active display's available
  geometry; input and window-management behavior still need device testing.

## Suggested implementation order

1. Keep the shared project/editor logic separate from platform-specific
   interpreter, filesystem, and process services.
2. Add a platform capability layer for interpreter discovery, file access,
   and script execution.
3. Build a minimal Android proof of concept that opens and saves a script
   before attempting the full project manager.
4. Add Android-specific touch navigation and external-display testing.
5. Add Android packaging only after the proof of concept builds reproducibly.

## Current scope of the responsive UI work

The responsive helper adjusts initial window sizing to the available screen
geometry and moves the project file browser into a bottom tab group on narrow
windows. It improves resizing on small desktop displays and gives an external
display a chance to provide its own usable window size. It does not claim that
the application is Android-ready.
