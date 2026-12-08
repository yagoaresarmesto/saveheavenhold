# SPDX-License-Identifier: Apache-2.0
"""Global Google Play game builds understood by the launcher."""

import json
from pathlib import Path

GLOBAL_BUILDS = {"3.57.0": 431, "3.58.0": 433}
DEFAULT_VERSION = "3.57.0"


def client_identity(version):
    return {"version": version, "version_code": GLOBAL_BUILDS[version], "region": "eu"}


def manifest_version(manifest):
    client = manifest.get("client") if isinstance(manifest, dict) else None
    version = client.get("version") if isinstance(client, dict) else None
    if not isinstance(version, str) or version not in GLOBAL_BUILDS:
        raise ValueError(f"Unsupported content manifest or client version: {version}")
    code = client.get("version_code", GLOBAL_BUILDS[version])
    if type(code) is not int or code != GLOBAL_BUILDS[version]:
        raise ValueError("The content manifest's game version and build code do not match.")
    return version


def installed_version(content_dir):
    """Unversioned resource directories predate the launcher and use the original build."""
    manifest = Path(content_dir) / "content-manifest.json"
    try:
        with manifest.open(encoding="utf-8") as stream:
            return manifest_version(json.load(stream))
    except FileNotFoundError:
        return DEFAULT_VERSION


def initial_zip(version):
    if version not in GLOBAL_BUILDS:
        raise ValueError(f"Unsupported Global game version: {version}")
    return f"master-global-v{version}.Android.zip"
