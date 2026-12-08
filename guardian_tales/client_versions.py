# SPDX-License-Identifier: Apache-2.0
"""Client builds recognized by the Global Google Play backend and launchers."""

import json
from pathlib import Path

DEFAULT_VERSION = "3.57.0"
VERSION_CODES = {DEFAULT_VERSION: 431, "3.58.0": 433}


def client_identity(version):
    return {"version": version, "version_code": VERSION_CODES[version], "region": "eu"}


def initial_zip(version):
    return f"master-global-v{version}.Android.zip"


def manifest_version(manifest):
    client = manifest.get("client") if isinstance(manifest, dict) else None
    version = client.get("version") if isinstance(client, dict) else None
    if not isinstance(version, str) or version not in VERSION_CODES:
        raise ValueError("Unsupported content manifest or client version")
    code = client.get("version_code", VERSION_CODES[version])
    if (
        type(code) is not int
        or code != VERSION_CODES[version]
        or client.get("market", "googleplay") != "googleplay"
        or client.get("region", "eu") not in ("eu", "Europe")
    ):
        raise ValueError("Content must match the Global Google Play client build for Europe")
    return version


def installed_version(content_dir):
    """Standalone legacy reference directories predate the installation manifest."""
    manifest = Path(content_dir) / "content-manifest.json"
    try:
        data = manifest.read_text(encoding="utf-8")
    except FileNotFoundError:
        return DEFAULT_VERSION
    return manifest_version(json.loads(data))
