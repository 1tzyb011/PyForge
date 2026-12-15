"""Published CPython release metadata from the official Python PEPs API."""
from __future__ import annotations

import json
import re
import urllib.request


PYTHON_RELEASES_URL = "https://peps.python.org/api/python-releases.json"
_VERSION = re.compile(r"^(\d+\.\d+\.\d+)(?:\s|$)")
_PRERELEASE = re.compile(r"\b(alpha|beta|candidate|rc)\s*(\d+)\b", re.IGNORECASE)


def parse_python_releases(document) -> list[dict]:
    """Normalize the official release feed into newest-first catalog entries."""
    if not isinstance(document, dict) or not isinstance(document.get("releases"), dict):
        raise ValueError("The Python release feed has an unexpected format.")

    metadata = document.get("metadata") or {}
    releases = []
    seen = set()

    for feature_version, versions in document["releases"].items():
        if not isinstance(versions, list):
            continue
        cycle = metadata.get(feature_version) or {}
        lifecycle = str(cycle.get("status", "unknown"))
        for release in versions:
            if not isinstance(release, dict) or release.get("state") != "actual":
                continue
            stage = str(release.get("stage") or "").strip()
            match = _VERSION.match(stage)
            if not match:
                continue
            version = match.group(1)
            date = str(release.get("date") or "")
            key = (version, stage.casefold(), date)
            if key in seen:
                continue
            seen.add(key)
            prerelease = bool(_PRERELEASE.search(stage))
            releases.append({
                "version": version,
                "feature_version": str(feature_version),
                "stage": stage,
                "date": date,
                "lifecycle": lifecycle,
                "kind": "Pre-release" if prerelease else "Stable",
            })

    def sort_key(item):
        numbers = tuple(int(part) for part in item["version"].split("."))
        return numbers + (item["date"], item["stage"].casefold())

    releases.sort(key=sort_key, reverse=True)
    return releases


def fetch_python_releases(timeout=12) -> list[dict]:
    request = urllib.request.Request(
        PYTHON_RELEASES_URL,
        headers={"User-Agent": "PyForge Interpreter Catalog"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(5 * 1024 * 1024 + 1)
    if len(payload) > 5 * 1024 * 1024:
        raise ValueError("The Python release catalog response was unexpectedly large.")
    return parse_python_releases(json.loads(payload.decode("utf-8")))


def python_release_url(release) -> str:
    """Return the matching official python.org release page."""
    version = str(release.get("version", "")).strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("The selected Python version is invalid.")
    slug = "".join(version.split("."))
    stage = str(release.get("stage", "")).lower()
    match = _PRERELEASE.search(stage)
    suffix = ""
    if match:
        marker = {"alpha": "a", "beta": "b", "candidate": "rc", "rc": "rc"}[match.group(1).lower()]
        suffix = marker + match.group(2)
    return f"https://www.python.org/downloads/release/python-{slug}{suffix}/"
