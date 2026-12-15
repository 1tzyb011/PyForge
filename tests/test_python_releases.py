from Core.python_releases import parse_python_releases, python_release_url


def test_parse_python_releases_filters_unpublished_and_sorts():
    feed = {
        "metadata": {
            "3.14": {"status": "bugfix"},
            "3.15": {"status": "feature"},
        },
        "releases": {
            "3.14": [
                {"stage": "3.14.1", "state": "actual", "date": "2025-12-02"},
                {"stage": "3.14.2", "state": "expected", "date": "2026-03-01"},
            ],
            "3.15": [
                {"stage": "3.15.0 candidate 2", "state": "actual", "date": "2026-08-20"},
                {"stage": "3.15.0 final", "state": "actual", "date": "2026-10-01"},
            ],
        },
    }

    releases = parse_python_releases(feed)
    assert [item["stage"] for item in releases] == [
        "3.15.0 final",
        "3.15.0 candidate 2",
        "3.14.1",
    ]
    assert releases[0]["lifecycle"] == "feature"
    assert releases[1]["kind"] == "Pre-release"


def test_release_page_url_handles_stable_and_candidate_versions():
    assert python_release_url({
        "version": "3.14.2",
        "stage": "3.14.2",
    }) == "https://www.python.org/downloads/release/python-3142/"
    assert python_release_url({
        "version": "3.15.0",
        "stage": "3.15.0 candidate 2",
    }) == "https://www.python.org/downloads/release/python-3150rc2/"
