from pathlib import Path
import sys

import pytest

from Core.kivy_runtime import (
    ProjectError,
    create_project,
    open_project_root,
    safe_project_name,
)


@pytest.mark.parametrize("name", ["", ".", "..", "folder/name", "bad:name", "trailing."])
def test_safe_project_name_rejects_invalid_names(name):
    with pytest.raises(ProjectError):
        safe_project_name(name)


def test_create_project_writes_portable_project(tmp_path):
    result = create_project(
        tmp_path,
        "SampleApp",
        interpreter=sys.executable,
        create_venv=False,
    )

    root = Path(result["destination"])
    assert root.is_dir()
    assert (root / "main.py").is_file()
    assert (root / "README.md").is_file()
    assert (root / "requirements.txt").is_file()
    assert (root / ".gitignore").is_file()
    assert (root / "SampleApp.forproj").is_file()

    opened_root, manifest, metadata = open_project_root(root / "SampleApp.forproj")
    assert opened_root == root
    assert manifest == root / "SampleApp.forproj"
    assert metadata["name"] == "SampleApp"
    assert metadata["entry_point"] == "main.py"


def test_open_project_accepts_legacy_directory(tmp_path):
    root = tmp_path / "Legacy"
    root.mkdir()
    (root / "pyforge.json").write_text(
        '{"format_version": 1, "name": "Legacy", "entry_point": "main.py"}',
        encoding="utf-8",
    )

    opened_root, manifest, metadata = open_project_root(root)
    assert opened_root == root
    assert manifest.name == "pyforge.json"
    assert metadata["name"] == "Legacy"



def test_project_virtual_environment_takes_priority(tmp_path):
    from Core.kivy_runtime import interpreter_for_project

    root = tmp_path / "Project"
    venv_python = (
        root / ".venv" / "Scripts" / "python.exe"
        if os.name == "nt"
        else root / ".venv" / "bin" / "python"
    )
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("stub", encoding="utf-8")
    configured = tmp_path / "configured-python"
    configured.write_text("stub", encoding="utf-8")

    resolved = interpreter_for_project(
        root,
        {"interpreter": str(configured)},
        override=sys.executable,
    )

    assert resolved == str(venv_python.resolve())


def test_project_manifest_interpreter_precedes_global_selection(tmp_path):
    from Core.kivy_runtime import interpreter_for_project

    root = tmp_path / "Project"
    root.mkdir()
    configured = tmp_path / "project-python"
    configured.write_text("stub", encoding="utf-8")

    resolved = interpreter_for_project(
        root,
        {"interpreter": str(configured)},
        override=sys.executable,
    )

    assert resolved == str(configured.resolve())



def test_frozen_app_requires_a_real_external_interpreter(monkeypatch):
    import Core.kivy_runtime as runtime

    monkeypatch.setattr(runtime.sys, "frozen", True, raising=False)
    monkeypatch.setattr(runtime, "discover_interpreters", lambda: [])

    with pytest.raises(ProjectError, match="No external Python interpreter"):
        runtime.default_interpreter()


def test_frozen_app_uses_discovered_python_not_pyforge_executable(monkeypatch, tmp_path):
    import Core.kivy_runtime as runtime

    python = tmp_path / ("python.exe" if os.name == "nt" else "python")
    python.write_text("stub", encoding="utf-8")
    monkeypatch.setattr(runtime.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        runtime, "discover_interpreters",
        lambda: [{"path": str(python), "version": "3.x", "label": "Python 3.x"}],
    )

    assert runtime.default_interpreter() == str(python)
