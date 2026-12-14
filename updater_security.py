"""
SceneryX - Auto-updater integrity helpers (v2.0.3 security hardening).

The auto-updater downloads an installer from the public `Updates/patches` branch and runs it
elevated. These helpers make sure that what gets executed is exactly what the release manifest
(`version.json`) announced:

  * the version tag is a strict `PRO_x.y.z` (it ends up in a file name),
  * the download URL points to this project's `Updates/patches` raw files over HTTPS,
  * the manifest carries a SHA-256 for that very version,
  * the downloaded file matches the SHA-256 before it is ever launched.

Pure functions, no network access: unit-tested in tests/test_updater_security.py.
"""

from __future__ import annotations

import hashlib
import hmac
import posixpath
import re
from typing import Any, Callable, Dict, Optional
from urllib.parse import unquote, urlsplit

PATCHES_HOST = "raw.githubusercontent.com"
PATCHES_PATH_PREFIX = "/wildbill75/SceneryX/Updates/patches/"

_VERSION_RE = re.compile(r"^PRO_\d{1,3}\.\d{1,3}\.\d{1,3}$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class UpdateManifestError(ValueError):
    """The release manifest is incomplete or points somewhere untrusted: do not install."""


def is_valid_patch_version(version: Any) -> bool:
    return bool(version) and bool(_VERSION_RE.match(str(version).strip()))


def is_trusted_download_url(url: Any) -> bool:
    """HTTPS, raw.githubusercontent.com, inside /wildbill75/SceneryX/Updates/patches/, no traversal, no query."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    if parts.scheme != "https" or (parts.hostname or "").lower() != PATCHES_HOST:
        return False
    if parts.username or parts.password or parts.port not in (None, 443):
        return False
    if parts.query or parts.fragment:
        return False
    decoded = unquote(parts.path)
    if "\\" in decoded or ".." in decoded.split("/"):
        return False
    norm = posixpath.normpath(decoded)
    return norm.startswith(PATCHES_PATH_PREFIX.rstrip("/") + "/")


def installer_file_name(version: str) -> str:
    return f"SceneryX_{version}_Setup.exe"


def select_release(manifest: Dict[str, Any], normalize: Callable[[Any], str]) -> Dict[str, str]:
    """
    Validates `manifest` and returns {"version", "download_url", "readme_url", "sha256"}.
    Raises UpdateManifestError when anything needed to verify the installer is missing or untrusted.
    The SHA-256 of the manifest applies to its `version`; it is only usable if that is also the
    announced `latest_version`.
    """
    if not isinstance(manifest, dict):
        raise UpdateManifestError("Manifest is not a JSON object")

    latest = normalize(manifest.get("latest_version") or manifest.get("version"))
    if not is_valid_patch_version(latest):
        raise UpdateManifestError(f"Invalid version tag in manifest: {latest!r}")
    hashed_version = normalize(manifest.get("version"))
    if hashed_version != latest:
        raise UpdateManifestError(
            f"Manifest SHA-256 belongs to {hashed_version!r}, not to latest version {latest!r}"
        )

    sha = str(manifest.get("sha256") or "").strip()
    if not _SHA256_RE.match(sha):
        raise UpdateManifestError("Manifest has no valid sha256 for this version")

    base = "https://" + PATCHES_HOST + PATCHES_PATH_PREFIX
    expected_name = installer_file_name(latest)
    download_url = str(manifest.get("download_url") or f"{base}patches/{latest}/{expected_name}").strip()
    if not is_trusted_download_url(download_url):
        raise UpdateManifestError("Download URL is not an Updates/patches URL of this project")
    if posixpath.basename(urlsplit(download_url).path) != expected_name:
        raise UpdateManifestError("Installer file name does not match the announced version")

    readme_url = str(manifest.get("readme_url") or f"{base}patches/{latest}/README.md").strip()
    if not is_trusted_download_url(readme_url):
        readme_url = f"{base}patches/{latest}/README.md"

    return {
        "version": latest,
        "download_url": download_url,
        "readme_url": readme_url,
        "sha256": sha.lower(),
    }


def sha256_of_file(path: str, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def file_matches_sha256(path: str, expected_hex: Optional[str]) -> bool:
    if not expected_hex or not _SHA256_RE.match(str(expected_hex).strip()):
        return False
    actual = sha256_of_file(path)
    return hmac.compare_digest(actual.lower(), str(expected_hex).strip().lower())
