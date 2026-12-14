"""PyForge cross-platform application entry point."""

import sys

from kivy_main import PyForgeApp


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else None
    PyForgeApp(launch_target=target).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
