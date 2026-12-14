"""Build the Windows Kivy bundle with Kivy's runtime DLL providers."""

from pathlib import Path
import sys

from PyInstaller.__main__ import run
from kivy_deps import angle, glew, sdl2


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
        "--collect-all", "winpty",
        "--hidden-import", "kivy_deps.sdl2",
        "--hidden-import", "kivy_deps.glew",
        "--hidden-import", "kivy_deps.angle",
        "--add-data", f"{root / 'Assets'};Assets",
        str(root / "PyForge.py"),
    ]

    # Kivy's default hook discovers provider modules. Include the native
    # runtime DLLs from the Kivy Windows wheels, as required by Kivy's
    # packaging guide.
    seen = set()
    for dependency in (sdl2, glew, angle):
        for directory in dependency.dep_bins:
            for binary in Path(directory).rglob("*"):
                if binary.is_file() and binary.suffix.lower() in {".dll", ".pyd"}:
                    resolved = str(binary.resolve())
                    if resolved not in seen:
                        seen.add(resolved)
                        args.extend(["--add-binary", f"{resolved};."])

    run(args)


if __name__ == "__main__":
    main()
