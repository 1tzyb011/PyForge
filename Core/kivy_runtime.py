"""Platform-aware project and script runtime for the Kivy frontend."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import traceback
from pathlib import Path


class ProjectError(ValueError):
    pass


def safe_project_name(name):
    name = name.strip()
    if not name or name in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise ProjectError("Choose a valid project name.")
    return name


def create_project(parent, name):
    name = safe_project_name(name)
    parent = Path(parent).expanduser()
    parent.mkdir(parents=True, exist_ok=True)
    root = parent / name
    if root.exists():
        raise ProjectError(f"{root} already exists.")
    root.mkdir(parents=True)
    starter = {
        "main.py": 'def main():\n    print("Hello from PyForge!")\n\nif __name__ == "__main__":\n    main()\n',
        "README.md": f"# {name}\n\nA Python project created with PyForge.\n",
        "requirements.txt": "# Add project dependencies here.\n",
        ".gitignore": "__pycache__/\n*.py[cod]\n.venv/\n",
    }
    try:
        for filename, content in starter.items():
            (root / filename).write_text(content, encoding="utf-8")
        (root / f"{name}.forproj").write_text(
            json.dumps({"format_version": 1, "name": name, "entry_point": "main.py"}, indent=2),
            encoding="utf-8",
        )
    except OSError:
        # Keep a partially created directory visible for recovery rather than deleting user data.
        raise
    return root


def run_script(path, timeout=30):
    """Run a script using the host interpreter on desktop.

    Android executes in the app's embedded Python runtime. This is not a
    security sandbox and only bundled/available modules can be imported.
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)

    if "ANDROID_ARGUMENT" not in os.environ and sys.platform != "android":
        try:
            result = subprocess.run(
                [sys.executable, str(path)],
                cwd=str(path.parent),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return result.stdout + result.stderr, result.returncode
        except subprocess.TimeoutExpired as exc:
            output = (exc.stdout or "") + (exc.stderr or "")
            if isinstance(output, bytes):
                output = output.decode(errors="replace")
            return output + f"\nExecution timed out after {timeout} seconds.", 124

    output = io.StringIO()
    namespace = {"__name__": "__main__", "__file__": str(path), "__package__": None}
    old_cwd = Path.cwd()
    try:
        os.chdir(path.parent)
        source = path.read_text(encoding="utf-8")
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            exec(compile(source, str(path), "exec"), namespace, namespace)
        return output.getvalue(), 0
    except BaseException:
        output.write(traceback.format_exc())
        return output.getvalue(), 1
    finally:
        os.chdir(old_cwd)
