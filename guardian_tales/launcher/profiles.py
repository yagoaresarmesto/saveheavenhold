# SPDX-License-Identifier: Apache-2.0
"""Region selection, per-region sessions and launcher settings."""

import json

from guardian_tales.content.versions import KR_VERSION, installed_version, is_kr


def initial_regions(profile, region_file):
    if region_file.is_file():
        marker = json.loads(region_file.read_text(encoding="utf-8"))
        base_region, region = marker["base"], marker["active"]
        if any(label not in ("Global", "KR") for label in (region, base_region)):
            raise ValueError("Invalid launcher region.")
    else:
        # Keep existing Global installations and standalone KR profiles in place.
        try:
            legacy = installed_version(profile / "local/client-data")
        except (OSError, ValueError, KeyError):
            legacy = None
        base_region = region = "KR" if is_kr(legacy) else "Global"
    return base_region, region


def profile_path(home, base_region, label):
    profile = home if label == base_region else home / "regions" / label
    if profile != home and profile.resolve() != home.resolve() / "regions" / label:
        raise ValueError("The region directory must stay inside the launcher profile.")
    return profile


def load_profile(profile, label, session_class, settings_name):
    profile.mkdir(parents=True, exist_ok=True)
    session = session_class(profile)
    settings_path = profile / settings_name
    settings = (
        json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    )
    if not isinstance(settings, dict):
        raise ValueError("Invalid launcher settings.")
    if label == "KR":
        # Keep the KR certificate directory even while Setup repairs an incomplete profile.
        session.client_version = KR_VERSION
        try:
            version = installed_version(session.content)
        except (OSError, ValueError):
            pass
        else:
            if is_kr(version):
                session.client_version = version
    return session, settings_path, settings


def write_settings(path, settings):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(settings), encoding="utf-8")
    temporary.replace(path)
