import pytest

pytest.importorskip("dulwich")

from Core.kivy_git import (
    commit_changes,
    create_branch,
    init_repository,
    recent_history,
    repository_status,
    stage_all,
    switch_branch,
    unstage_all,
)


def test_git_stage_commit_history_and_branch_workflow(tmp_path):
    root = tmp_path / "Sample"
    root.mkdir()
    original = "print('hello')\n"
    (root / "main.py").write_text(original, encoding="utf-8")

    init_repository(root)
    snapshot = repository_status(root)
    original_branch = snapshot["branch"]
    assert original_branch
    assert snapshot["untracked"] == ["main.py"]

    stage_all(root)
    snapshot = repository_status(root)
    assert snapshot["staged"]
    assert not snapshot["untracked"]

    commit_id = commit_changes(
        root,
        "Initial commit",
        "PyForge Test",
        "test@example.invalid",
    )
    assert commit_id

    history = recent_history(root)
    assert history[0]["message"] == "Initial commit"
    assert history[0]["author"] == "PyForge Test <test@example.invalid>"

    (root / "main.py").write_text("print('changed')\n", encoding="utf-8")
    assert repository_status(root)["unstaged"] == ["main.py"]

    unstage_all(root)
    assert not repository_status(root)["staged"]
    (root / "main.py").write_text(original, encoding="utf-8")

    created = create_branch(root, "feature/ui")
    assert created == "feature/ui"
    assert repository_status(root)["branch"] == "feature/ui"

    switch_branch(root, original_branch)
    assert repository_status(root)["branch"] == original_branch


def test_git_commit_requires_staged_changes(tmp_path):
    root = tmp_path / "NoChanges"
    root.mkdir()
    init_repository(root)
    with pytest.raises(Exception, match="staged changes"):
        commit_changes(root, "Empty", "Test", "test@example.invalid")
