"""Git operations for PyForge using Dulwich, without requiring a Git executable."""
from __future__ import annotations

import configparser
import re
from pathlib import Path


class GitIntegrationError(RuntimeError):
    """Raised when a Git operation cannot be completed."""


def _porcelain():
    try:
        from dulwich import porcelain
    except ImportError as exc:
        raise GitIntegrationError(
            "Git support is unavailable. Install the Dulwich dependency and restart PyForge."
        ) from exc
    return porcelain


def _repository_root(path) -> Path:
    candidate = Path(path).expanduser().resolve()
    if candidate.is_file():
        candidate = candidate.parent
    for parent in (candidate, *candidate.parents):
        if (parent / ".git").is_dir():
            return parent
    raise GitIntegrationError("No Git repository was found. Initialize one in this project first.")


def _decode(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _paths(values):
    if values is None:
        return []
    if isinstance(values, (str, bytes, Path)):
        values = [values]
    return [_decode(value) for value in values]


def _change_rows(staged):
    rows = []
    if not isinstance(staged, dict):
        return rows
    for change, paths in staged.items():
        for path in _paths(paths):
            rows.append({"change": _decode(change).upper(), "path": path})
    return sorted(rows, key=lambda item: (item["change"], item["path"].casefold()))


def repository_status(path) -> dict:
    """Return staged, unstaged and untracked paths for the containing repository."""
    root = _repository_root(path)
    porcelain = _porcelain()
    snapshot = porcelain.status(str(root))
    try:
        branch = porcelain.active_branch(str(root))
    except (KeyError, ValueError):
        branch = None
    return {
        "root": str(root),
        "branch": _decode(branch) if branch else "detached HEAD",
        "staged": _change_rows(getattr(snapshot, "staged", {})),
        "unstaged": _paths(getattr(snapshot, "unstaged", [])),
        "untracked": _paths(getattr(snapshot, "untracked", [])),
    }


def init_repository(path) -> str:
    root = Path(path).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    if (root / ".git").exists():
        raise GitIntegrationError("This folder is already a Git repository.")
    _porcelain().init(str(root))
    return str(root)


def stage_all(path) -> dict:
    root = _repository_root(path)
    _porcelain().add(str(root), paths=["."])
    return repository_status(root)


def unstage_all(path) -> dict:
    root = _repository_root(path)
    snapshot = repository_status(root)
    if snapshot["staged"]:
        _porcelain().reset(str(root), mode="mixed")
    return repository_status(root)


def commit_changes(path, message, author_name, author_email) -> str:
    root = _repository_root(path)
    message = str(message or "").strip()
    author_name = str(author_name or "").strip()
    author_email = str(author_email or "").strip()
    if not message:
        raise GitIntegrationError("Enter a commit message.")
    if not author_name or not author_email or "\n" in author_name or "\n" in author_email:
        raise GitIntegrationError("Enter a valid author name and email.")
    snapshot = repository_status(root)
    if not snapshot["staged"]:
        raise GitIntegrationError("There are no staged changes to commit.")
    identity = f"{author_name} <{author_email}>".encode("utf-8")
    result = _porcelain().commit(
        str(root),
        message=message.encode("utf-8"),
        author=identity,
        committer=identity,
    )
    return _decode(result)


def list_branches(path) -> list[str]:
    root = _repository_root(path)
    return sorted(
        (_decode(name) for name in _porcelain().branch_list(str(root))),
        key=str.casefold,
    )


def create_branch(path, name) -> str:
    root = _repository_root(path)
    name = str(name or "").strip()
    if not name or not re.fullmatch(r"[A-Za-z0-9._/-]+", name):
        raise GitIntegrationError("Use a branch name containing letters, numbers, dots, slashes or hyphens.")
    if name.startswith("/") or name.endswith("/") or ".." in name:
        raise GitIntegrationError("That branch name is not valid.")
    porcelain = _porcelain()
    porcelain.branch_create(str(root), name)
    porcelain.checkout(str(root), target=name)
    return name


def switch_branch(path, name) -> str:
    root = _repository_root(path)
    name = str(name or "").strip()
    if not name:
        raise GitIntegrationError("Choose a branch first.")
    snapshot = repository_status(root)
    if snapshot["staged"] or snapshot["unstaged"]:
        raise GitIntegrationError("Commit or unstage your tracked changes before switching branches.")
    _porcelain().checkout(str(root), target=name)
    return name


def list_remotes(path) -> list[dict]:
    root = _repository_root(path)
    config_path = root / ".git" / "config"
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(config_path, encoding="utf-8")
    remotes = []
    for section in parser.sections():
        if section.startswith('remote "') and section.endswith('"'):
            name = section[8:-1]
            url = parser.get(section, "url", fallback="")
            if name:
                remotes.append({"name": name, "url": url})
    return sorted(remotes, key=lambda item: item["name"].casefold())


def add_remote(path, name, url) -> str:
    root = _repository_root(path)
    name = str(name or "").strip()
    url = str(url or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise GitIntegrationError("Remote names may contain letters, numbers, dots, underscores and hyphens.")
    if not (
        url.startswith(("https://", "ssh://", "git://"))
        or re.match(r"^[^/@\s]+@[^:/\s]+:.+", url)
    ):
        raise GitIntegrationError("Enter an HTTPS, SSH or Git remote URL.")
    _porcelain().remote_add(str(root), name, url)
    return name


def _remote_auth(username=None, password=None):
    values = {}
    if username:
        values["username"] = str(username)
    if password:
        values["password"] = str(password)
    return values


def pull_remote(path, remote="origin", username=None, password=None):
    root = _repository_root(path)
    remote = str(remote or "origin").strip()
    if not remote:
        raise GitIntegrationError("Choose a remote first.")
    return _porcelain().pull(
        str(root),
        remote_location=remote,
        ff_only=True,
        **_remote_auth(username, password),
    )


def push_remote(path, remote="origin", username=None, password=None):
    root = _repository_root(path)
    remote = str(remote or "origin").strip()
    if not remote:
        raise GitIntegrationError("Choose a remote first.")
    return _porcelain().push(
        str(root),
        remote_location=remote,
        set_upstream=True,
        **_remote_auth(username, password),
    )


def recent_history(path, limit=20) -> list[dict]:
    root = _repository_root(path)
    try:
        from dulwich.repo import Repo
    except ImportError as exc:
        raise GitIntegrationError("Git support is unavailable because Dulwich is not installed.") from exc

    repository = Repo(str(root))
    try:
        walker = repository.get_walker(max_entries=max(1, min(int(limit), 100)))
        entries = []
        for item in walker:
            commit = item.commit
            message = _decode(commit.message).strip().splitlines()
            entries.append({
                "id": _decode(commit.id)[:10],
                "message": message[0] if message else "(no message)",
                "author": _decode(commit.author),
                "timestamp": int(commit.commit_time),
            })
        return entries
    finally:
        repository.close()
