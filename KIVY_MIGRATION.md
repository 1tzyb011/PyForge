# Kivy migration prototype

This branch introduces a Kivy frontend intended to become the shared UI for
Windows, Linux and Android. The existing Qt frontend remains available while
the migration is reviewed and the feature set is rebuilt.

## Desktop

```bash
python -m pip install -r requirements-kivy.txt
python kivy_main.py
```

## Android

The project includes a starter `buildozer.spec`. Build Android packages on
Linux with Buildozer and its Android SDK/NDK toolchain:

```bash
python -m pip install buildozer
buildozer android debug
```

The first Android prototype supports creating a project in the app's private
storage, opening/saving Python files there, and running a script in the
embedded Python runtime. Desktop runs scripts with the host Python executable.

## Important limitations

- Android script execution runs inside the app's embedded interpreter, not a
  separate process. It is not a sandbox. Only modules packaged with the app or
  available in the embedded runtime can be imported.
- Desktop virtual environments, pip package installation, shell terminals,
  debugging, Git integration, syntax-aware editor features and project import/
  export are not migrated yet.
- Android projects currently live in app-private storage. Import/export and
  access to shared storage need a separate Android storage workflow.
- This is a migration prototype, not a replacement for the existing Qt release.
  Do not remove the Qt frontend until feature parity and platform tests pass.

## Migration approach

1. Establish a working shared Kivy application and Android packaging pipeline.
2. Rebuild editor tabs, project explorer, syntax highlighting and diagnostics.
3. Add platform-specific script execution and dependency management.
4. Test Windows, Linux, Android phones and Android external displays.
5. Retire the Qt frontend only after feature parity.
