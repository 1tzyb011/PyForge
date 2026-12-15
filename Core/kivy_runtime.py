"""Platform and project services shared by PyForge's Kivy front end."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from Core.project_builder import build_project
from Core.project_format import (
    ProjectFormatError,
    find_project_manifest,
    load_project_manifest,
    write_project_manifest,
)

ANDROID = "ANDROID_ARGUMENT" in os.environ or sys.platform == "android"


class ProjectError(ValueError):
    """An invalid or unavailable PyForge project operation."""


def safe_project_name(name):
    name = str(name or "").strip()
    if (
        not name or name in {".", ".."}
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or name.endswith((".", " "))
    ):
        raise ProjectError("Choose a valid project name.")
    return name


def default_projects_dir(app_data_dir=None):
    if ANDROID:
        root = Path(app_data_dir or Path.home() / ".pyforge")
        return root / "projects"
    return Path.home() / "PyForgeProjects"


def discover_interpreters():
    """Return available desktop Python interpreters, newest/current first."""
    if ANDROID:
        return [{"path": sys.executable, "version": sys.version.split()[0], "label": "App Python"}]
    candidates = []
    seen = set()

    def add(path):
        if not path:
            return
        path = os.path.abspath(os.path.expanduser(str(path)))
        key = os.path.normcase(path)
        if key not in seen and Path(path).is_file():
            seen.add(key)
            candidates.append(path)

    # In a PyInstaller build sys.executable is PyForge.exe, not Python.
    if not getattr(sys, "frozen", False):
        add(sys.executable)
    for command in ("python", "python3", "py"):
        add(shutil.which(command))
    launcher = shutil.which("py") if os.name == "nt" else None
    if launcher:
        try:
            result = subprocess.run(
                [launcher, "-0p"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=5,
            )
            for line in result.stdout.splitlines():
                path = line.strip().split(None, 2)
                if len(path) == 3:
                    add(path[-1].strip('"'))
        except (OSError, subprocess.SubprocessError):
            pass

    interpreters = []
    for path in candidates:
        try:
            result = subprocess.run(
                [path, "-c", "import sys; print(sys.version.split()[0])"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=3,
            )
            if result.returncode == 0:
                version = result.stdout.strip().splitlines()[0]
                interpreters.append({"path": path, "version": version, "label": f"Python {version}"})
        except (OSError, subprocess.SubprocessError, IndexError):
            continue
    return interpreters


def interpreter_for_project(project_root=None, manifest=None, override=None):
    """Resolve a project virtualenv before its configured/global interpreter."""
    if ANDROID:
        return sys.executable
    if project_root:
        root = Path(project_root)
        candidates = (
            root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
            root / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
        )
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate.resolve())
    configured = (manifest or {}).get("interpreter", "")
    if configured and Path(configured).is_file():
        return str(Path(configured).resolve())
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path.resolve())
    return default_interpreter()


def default_interpreter():
    """Return a real Python interpreter, not a frozen PyForge executable."""
    if ANDROID:
        return sys.executable
    available = discover_interpreters()
    if available:
        return available[0]["path"]
    if not getattr(sys, "frozen", False):
        return sys.executable
    raise ProjectError(
        "No external Python interpreter was found. Install Python or choose "
        "an interpreter executable in the Python manager."
    )


def create_project(parent, name, interpreter=None, create_venv=False):
    """Create a project while preserving existing files in an existing folder."""
    name = safe_project_name(name)
    parent = Path(parent).expanduser().resolve()
    if not parent.is_dir():
        raise ProjectError(f"Project parent folder does not exist: {parent}")
    destination = parent / name
    if destination.exists() and not destination.is_dir():
        raise ProjectError(f"A file already exists at {destination}")

    if not ANDROID:
        chosen = interpreter or default_interpreter()
        try:
            return build_project(
                destination=destination,
                project_name=name,
                interpreter=chosen,
                create_venv=bool(create_venv),
            )
        except Exception as exc:
            raise ProjectError(str(exc)) from exc

    destination.mkdir(parents=True, exist_ok=True)
    starter = {
        "main.py": (
            "def main():\n"
            f'    print("Hello from {name}!")\n\n'
            "if __name__ == \"__main__\":\n"
            "    main()\n"
        ),
        "README.md": f"# {name}\n\nA Python project created with PyForge.\n",
        "requirements.txt": "# Add packages bundled with the PyForge Android app here.\n",
        ".gitignore": "__pycache__/\n*.py[cod]\n.venv/\n",
    }
    created, skipped = [], []
    for filename, content in starter.items():
        target = destination / filename
        if target.exists():
            skipped.append(filename)
            continue
        target.write_text(content, encoding="utf-8")
        created.append(filename)

    manifest_path = destination / f"{name}.forproj"
    metadata = {
        "format_version": 1,
        "name": name,
        "template": "python.basic_application",
        "language": "python",
        "entry_point": "main.py",
        "interpreter": "",
        "dependencies": [],
        "environment": {"enabled": False, "path": None, "status": "unavailable_on_android"},
    }
    if manifest_path.exists():
        skipped.append(manifest_path.name)
    else:
        write_project_manifest(manifest_path, metadata)
        created.append(manifest_path.name)
    return {
        "destination": str(destination),
        "project_file": str(manifest_path),
        "created_files": created,
        "skipped_files": skipped,
        "environment_status": "disabled",
        "environment_error": "Android uses the app-bundled Python runtime; desktop virtual environments are unavailable.",
    }


def open_project_root(path):
    """Accept a project folder, .forproj manifest or legacy pyforge.json."""
    candidate = Path(path).expanduser().resolve()
    if candidate.is_file():
        if candidate.suffix.lower() not in {".forproj", ".json"}:
            raise ProjectError("Select a project folder or a .forproj manifest.")
        root = candidate.parent
    else:
        root = candidate
    if not root.is_dir():
        raise ProjectError(f"Project folder does not exist: {root}")
    manifest_path = find_project_manifest(root)
    metadata = {}
    if manifest_path:
        try:
            metadata = load_project_manifest(manifest_path)
        except ProjectFormatError as exc:
            raise ProjectError(str(exc)) from exc
    return root, manifest_path, metadata


def create_standalone_script(path):
    target = Path(path).expanduser().resolve()
    if target.suffix.lower() != ".py":
        target = target.with_suffix(".py")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text("# Write your Python code here.\n", encoding="utf-8")
    return target


def parse_python(source, filename="<editor>"):
    """Return syntax diagnostics without raising into the UI."""
    import ast
    try:
        ast.parse(source, filename=filename)
        return []
    except SyntaxError as exc:
        return [{
            "severity": "error",
            "message": exc.msg,
            "line": exc.lineno or 1,
            "column": exc.offset or 1,
            "filename": filename,
        }]
