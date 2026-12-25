# SPDX-License-Identifier: Apache-2.0
"""Versioned Google Play distributions supported by the local launcher."""

import json
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path


@dataclass(frozen=True)
class Distribution:
    region: str
    name: str
    channel: str
    package: str
    app_id: str
    service: str
    zone: timezone


GLOBAL = Distribution(
    region="eu",
    name="Europe",
    channel="global",
    package="com.kakaogames.gdts",
    app_id="422316",
    service="KakaoGlobal",
    zone=timezone.utc,
)
KOREA = Distribution(
    region="kr",
    name="Korea",
    channel="kr",
    package="com.kakaogames.gdtskr",
    app_id="441530",
    service="KakaoKorea",
    zone=timezone(timedelta(hours=9)),
)


@dataclass(frozen=True)
class ClientBuild:
    code: int
    distribution: Distribution
    resource_build: str
    derive_orbital_floors: bool = False
    pickup_collaboration: int | None = None


# Version strings also identify unmodified assetbundle-version files.
# Keep the resource build as text so the CDN path retains leading zeroes.
CLIENTS = {
    "3.57.0": ClientBuild(431, GLOBAL, "0491"),
    "3.58.0": ClientBuild(433, GLOBAL, "0491", derive_orbital_floors=True, pickup_collaboration=7),
    "3.59.0": ClientBuild(435, KOREA, "03476", derive_orbital_floors=True),
}
# Defaults for unversioned content and an empty KR profile, respectively.
DEFAULT_VERSION = "3.57.0"
KR_VERSION = "3.59.0"
BUILDS = {v: build.code for v, build in CLIENTS.items()}
GLOBAL_BUILDS = {v: build.code for v, build in CLIENTS.items() if build.distribution == GLOBAL}


def build_for(version):
    """Preserve legacy defaults for optional lookups. Imports validate versions separately."""
    return CLIENTS.get(version, CLIENTS[DEFAULT_VERSION])


def is_kr(version):
    return build_for(version).distribution == KOREA


def region(version):
    return build_for(version).distribution.region


def package_name(version):
    return build_for(version).distribution.package


def app_id(version):
    return build_for(version).distribution.app_id


def cdn_path(version):
    build = build_for(version)
    return f"/live/{build.distribution.channel}/{build.resource_build}"


def master_path(version):
    if version not in CLIENTS:
        raise ValueError(f"Unsupported game version: {version}")
    return f"master-{CLIENTS[version].distribution.channel}-v{version}"


def client_identity(version):
    build = CLIENTS[version]
    return {"version": version, "version_code": build.code, "region": build.distribution.region}


def manifest_version(manifest):
    client = manifest.get("client") if isinstance(manifest, dict) else None
    version = client.get("version") if isinstance(client, dict) else None
    if not isinstance(version, str) or version not in CLIENTS:
        raise ValueError(f"Unsupported content manifest or client version: {version}")
    build = CLIENTS[version]
    code = client.get("version_code", build.code)
    if type(code) is not int or code != build.code:
        raise ValueError("The content manifest's game version and build code do not match.")
    distribution = build.distribution
    service = client.get("region", distribution.region)
    allowed = (distribution.region, distribution.name.casefold())
    if not isinstance(service, str) or service.casefold() not in allowed:
        raise ValueError("The content manifest's region and build do not match.")
    if client.get("package", distribution.package) != distribution.package:
        raise ValueError("The content manifest's Android package and build do not match.")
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
    return master_path(version) + ".Android.zip"
