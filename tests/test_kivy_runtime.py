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
