"""
SceneryX release manifest (version.json) writer, used by build_pipeline.py.

The auto-updater (updater_security.select_release) only offers a patch when version.json is
complete and consistent: `version` == `latest_version`, the installer's SHA-256, and a download URL
whose file name matches the version. Before this module the build printed the SHA-256 but left
version.json half updated, so a pushed manifest silently offered nothing to anybody.

Pure functions, no Windows imports: tested in tests/test_release_manifest.py.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from typing import Any, Dict, Optional

import updater_security

PATCHES_RAW_BASE = "https://" + updater_security.PATCHES_HOST + updater_security.PATCHES_PATH_PREFIX + "patches"


def _normalize(v: Any) -> str:
    """Same normalization as the app's Api._normalize_version_tag (RC_v1.2.3 -> PRO_1.2.3)."""
    if not v:
        return v
    return re.sub(r"^RC_v?", "PRO_", str(v).strip(), flags=re.IGNORECASE)


def build_release_fields(
    manifest: Dict[str, Any],
    version_tag: str,
    installer_sha256: str,
    published_at: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Returns a copy of `manifest` with every field of the release written consistently.
    PRO builds update the fields the auto-updater reads; LITE builds only update the lite_* fields
    (LITE is not auto-updated), so a LITE build never breaks the PRO update channel.
    """
    cfg = dict(manifest or {})
    tag = _normalize(version_tag)
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", tag or "")
    if not m:
        raise ValueError(f"Version tag without x.y.z: {version_tag!r}")
    sha = str(installer_sha256 or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("Installer SHA-256 must be 64 hex characters")
    release_name = f"SceneryX_{tag}"
    when = published_at or date.today().isoformat()

    if tag.upper().startswith("LITE"):
        cfg["lite_version"] = tag
        cfg["lite_release_name"] = release_name
        cfg["lite_sha256"] = sha
        cfg["lite_published_at"] = when
        return cfg

    if not updater_security.is_valid_patch_version(tag):
        raise ValueError(f"PRO version tag must look like PRO_x.y.z, got {tag!r}")
    installer = updater_security.installer_file_name(tag)
    cfg.update({
        "app_name": cfg.get("app_name") or "SceneryX",
        "stage": "PRO",
        "release_name": release_name,
        "major": int(m.group(1)),
        "minor": int(m.group(2)),
        "patch": int(m.group(3)),
        "version": tag,
        "latest_version": tag,
        "sha256": sha,
        "published_at": when,
        "installer_filename": installer,
        "download_url": f"{PATCHES_RAW_BASE}/{tag}/{installer}",
        "readme_url": f"{PATCHES_RAW_BASE}/{tag}/README.md",
    })
    return cfg


def validate_for_updater(manifest: Dict[str, Any]) -> Dict[str, str]:
    """Runs the exact check the installed app runs. Raises UpdateManifestError if it would be refused."""
    return updater_security.select_release(manifest, _normalize)


def write_release_manifest(path: str, version_tag: str, installer_sha256: str,
                           published_at: Optional[str] = None) -> Dict[str, Any]:
    """Updates version.json in place (atomic) and, for PRO, checks the app would accept it."""
    current: Dict[str, Any] = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            current = json.load(f)
    cfg = build_release_fields(current, version_tag, installer_sha256, published_at)
    if not _normalize(version_tag).upper().startswith("LITE"):
        validate_for_updater(cfg)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return cfg
