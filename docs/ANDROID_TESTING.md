# Testing PyForge on Android without a PC

GitHub Actions builds the Android debug APK in the cloud. No Android Studio, local SDK or PC is needed.

## Get the APK from your phone

1. Open the PyForge repository on GitHub and tap **Actions**.
2. Select **Build PyForge Android APK**.
3. For a manual build, tap **Run workflow**, choose `feature/kivy-git-python-catalog`, and start the run. A push to that branch also starts the workflow.
4. Open the newest run. Wait for the **Build debug APK** job to finish successfully.
5. Scroll to **Artifacts** and download `PyForge-Android-APK`.
6. Extract the ZIP using your phone's file manager.
7. Tap the APK to install it. Android may ask you to allow your browser or file manager to install apps from that source.
8. Open PyForge and run the test checklist below.

The artifact is a debug build for testing, not a Play Store release. A failed or cancelled build does not produce a usable APK. Open the failed workflow run and inspect its log rather than trying an old artifact.

## First test checklist

- Create a project and add a Python file.
- Run the file and confirm output appears in **Run Console**.
- Open **Git**, initialize a repository, stage project files and make a local commit.
- Edit a tracked file, refresh Git status and confirm it is listed as modified.
- Create a branch and switch back to the original branch.
- Open **Python**, refresh the release catalog and open an official python.org release page.
- Close and reopen the project to confirm files and its local Git repository are still present.

## Android limits

- The APK runs the Python interpreter bundled into that APK. The release catalog is informational and opens official release pages; it cannot replace the interpreter inside an installed APK.
- Android does not expose a normal desktop shell to the app. Python scripts run through **Run Console**, not the desktop Terminal.
- Project files are stored in app-private storage. Shared-storage import/export is not implemented yet.
- Git local operations work inside the project directory. Remote pull/push depends on the remote server and its authentication method; private HTTPS remotes may require a username and access token. Credentials are entered for an operation and are not saved by PyForge.
- This is an alpha debug build. Back up important project files before testing.
