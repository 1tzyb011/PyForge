"""PyForge cross-platform application entry point."""

import sys

from Core.diagnostics import install_diagnostics, start_ui_freeze_watchdog
from kivy_main import PyForgeApp


def main():
    install_diagnostics()
    target = sys.argv[1] if len(sys.argv) > 1 else None
    app = PyForgeApp(launch_target=target)
    start_ui_freeze_watchdog(app)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
