"""PyForge cross-platform application entry point."""

import sys

from Core.diagnostics import install_diagnostics
from kivy_main import PyForgeApp


def main():
    install_diagnostics()
    target = sys.argv[1] if len(sys.argv) > 1 else None
    PyForgeApp(launch_target=target).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
