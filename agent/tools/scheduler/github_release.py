"""Read the latest stable release of a public GitHub repository."""

import re
from urllib.parse import quote

import requests


DEFAULT_CHECK_SECONDS = 3600
MIN_CHECK_SECONDS = 60

_REPOSITORY = re.compile(
    r"(?:https://github\.com/)?([A-Za-z0-9][A-Za-z0-9-]{0,38})/"
    r"([A-Za-z0-9_.-]{1,100}?)(?:\.git)?/?",
    re.IGNORECASE,
)


def normalize_repository(value: str) -> str:
    match = _REPOSITORY.fullmatch(value.strip()) if isinstance(value, str) else None
    if not match or match[2] in {".", ".."}:
        raise ValueError("Expected a GitHub repository (owner/repo or https://github.com/owner/repo).")
    return f"{match[1]}/{match[2]}".lower()


def fetch_latest_release(repository: str):
    repository = normalize_repository(repository)
    releases_url = f"https://api.github.com/repos/{repository}/releases"
    options = {
        "headers": {"Accept": "application/vnd.github+json"},
        "timeout": 10,
        "allow_redirects": False,
    }
    try:
        response = requests.get(f"{releases_url}/latest", **options)
        if response.status_code == 404:
            # An accessible repository can have no stable release yet. Check
            # its release list to distinguish that from a private/missing repo.
            listing = requests.get(releases_url, params={"per_page": 1}, **options)
            if listing.status_code == 200:
                return None
            response = listing
        if response.status_code != 200:
            raise ValueError(f"GitHub release check failed (HTTP {response.status_code}).")
        release = response.json()
    except requests.RequestException as exc:
        raise ValueError("Could not read the latest GitHub release.") from exc

    if not isinstance(release, dict):
        raise ValueError("GitHub returned an invalid release.")
    release_id = release.get("id")
    tag = release.get("tag_name")
    if type(release_id) is not int or release_id <= 0 or not isinstance(tag, str) or not tag:
        raise ValueError("GitHub returned an invalid release ID or tag.")
    return {
        "id": release_id,
        "tag": tag,
        "url": f"https://github.com/{repository}/releases/tag/{quote(tag, safe='')}",
    }
