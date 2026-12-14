"""Build the Windows Kivy bundle with Kivy's runtime DLL providers."""

from pathlib import Path
import sys

from PyInstaller.__main__ import run


def main():
    root = Path(__file__).resolve().parents[1]
    args = [
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name", "PyForge",
        "--distpath", str(root / "dist"),
        "--workpath", str(root / "build"),
        "--specpath", str(root),
        "--collect-all", "pygments",
        "--collect-all", "pyte",
        "--collect-all", "kivy_deps.sdl2",
        "--collect-all", "kivy_deps.glew",
        "--collect-all", "kivy_deps.angle",
        "--add-data", f"{root / 'Assets'};Assets",
        str(root / "PyForge.py"),
    ]

    # Kivy's default PyInstaller hook discovers providers. The Windows wheels
    # still need their SDL2/GLEW/ANGLE runtime packages included.
    run(args)


if __name__ == "__main__":
    main()
