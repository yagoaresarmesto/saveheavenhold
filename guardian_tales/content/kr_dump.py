# SPDX-License-Identifier: Apache-2.0
"""Prepare offline KR resources from a device dump and a matching public table snapshot."""

import hashlib
import json
import re

from .content_pack import resource_name
from .static_tables import MAX_PACKET, compress, decode, record_bytes, records
from .versions import cdn_path, is_kr

REQUIRED = {
    "heroes",
    "items",
    "exps2",
    "constants",
    "chapterdata",
    "stages",
    "quests",
    "stagemetaitem",
    "monsters-bin",
    "guildraid2",
    "seasondate",
    "__checksum__",
}


def _read(directory, name, limit):
    path = directory / name
    if (
        not path.is_file()
        or path.is_symlink()
        or path.stat().st_size > limit
        or not path.resolve().is_relative_to(directory.resolve())
    ):
        raise ValueError(f"Missing or invalid Korean offline data: {path}")
    return path.read_bytes()


def normalize(body):
    """Validate the server's individual checksums before removing blank separators."""
    raw = decode(body)
    canonical = b"\n".join(line for line in raw.split(b"\n") if line) + b"\n"
    _, entries = records(canonical)
    if not REQUIRED.issubset(entries):
        raise ValueError("Incomplete Korean startup tables")
    return canonical, entries


class KoreanSnapshot:
    def __init__(self, source, version):
        if not is_kr(version):
            raise ValueError("A Korean client version is required.")
        self.cache = source.parent / "cache"
        self.root = source.parent.parent / ("Offline_" + version)
        if self.root.is_symlink() or self.cache.is_symlink():
            raise ValueError("Use a local snapshot and game cache.")
        if _read(self.root, "assetbundle-version", 4096) != _read(
            source, "assetbundle-version", 4096
        ):
            raise ValueError("The Korean snapshot and resource versions do not match.")
        info = json.loads(_read(self.root, "app-info.json", 65536))["Body"]["AppInfoData"]
        meta = json.loads(_read(self.root, "live_api.json", 65536))
        if (
            meta["version"] != version
            or meta["request"]["api"] != "/static-data/get"
            or meta["host"] != "kr-api.live.guardiantales.com"
            or info["ForceUpdateVersion"] != "v" + version
            or not info["CdnAddress"].endswith(cdn_path(version))
        ):
            raise ValueError(f"Select the Korean {version} snapshot for this build.")
        self.checksum = meta["body_sha256"]

    def add_supplements(self, files):
        # Optional localized CDN payloads stay in their original game format.
        for language in ("koKR", "frFR"):
            name = "static_data/strings-bin-" + language
            path = self.root / name
            if not path.is_file() or name in files:
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(self.root.resolve()):
                raise ValueError("Localization must remain within the Korean snapshot.")
            if not 0 < path.stat().st_size <= MAX_PACKET:
                raise ValueError("Invalid Korean localization size.")
            files[name] = path
        for p in (self.root / "media").rglob("*"):
            if not p.is_file():
                continue
            name = resource_name(p.relative_to(self.root).as_posix())
            if not re.fullmatch(
                r"media/(?:guildraid/[\w.]+\.png|terms/(?:kr|console)/[\w.]+\.txt)", name
            ):
                continue
            if p.is_symlink() or not p.resolve().is_relative_to(self.root.resolve()):
                raise ValueError("Media must remain within the Korean snapshot.")
            files.setdefault(name, p)

    def validate_resources(self, names):
        required = {
            "AssetBundles/Android/Android",
            "Android.index",
            "assetbundle-version",
            "static_data/strings-bin-enUS",
            "static_data/monsters-bin",
            "patch-index",
        }
        if not required <= names or not all(
            any(n.startswith(prefix) for n in names)
            for prefix in ("Tilemaps/", "GameScript/", "AssetBundles/Android/ui/")
        ):
            raise ValueError("The Korean dump is missing startup resources.")

    def verify_install(self, installed):
        # The public manifest and cache come from the same Korean release.
        # An optional inventory pins the opaque game files without opening them.
        if (self.root / "resource-hashes.json").is_file():
            pinned = json.loads(_read(self.root, "resource-hashes.json", 8 * 1024**2))
            if not isinstance(pinned, dict) or not pinned:
                raise ValueError("Invalid Korean resource inventory.")
            for name, expected in pinned.items():
                if installed.get(name, {}).get("sha256") != expected or not isinstance(
                    expected, str
                ):
                    raise ValueError("Korean resource missing or changed: " + name)

    def prepare_tables(self, reference, progress):
        if progress:
            progress("Checking Korean startup tables", 0, 0)
        body = _read(self.root, "static_data_get.bin", MAX_PACKET)
        if hashlib.sha256(body).hexdigest() != self.checksum:
            raise ValueError("Korean startup data differs from its capture.")
        canonical, entries = normalize(body)
        for name, (_, content, _) in entries.items():
            if name.endswith("-bin"):
                if not re.fullmatch("[a-z0-9_-]+", name) or _read(
                    self.cache, name, MAX_PACKET
                ) != record_bytes(name, content):
                    raise ValueError(f"The Korean cache and startup table differ: {name}")
        strings = _read(self.cache, "strings-bin-enUS", MAX_PACKET)
        if not strings.startswith(b"k1ng"):
            raise ValueError("Expected the English KR cache.")
        (reference / "strings-bin-enUS").write_bytes(strings)
        packed = compress(canonical)
        if decode(packed) != canonical:
            raise ValueError("Korean startup table round trip failed.")
        (reference / "static_data_get.bin").write_bytes(packed)
        (reference / "static_data_check.bin").write_text(
            json.dumps(
                {
                    "UpToDate": True,
                    "Checksum": entries["__checksum__"][1],
                    "QuitGameWhenStaticDataUpdateNeeded": False,
                }
            ),
            encoding="utf-8",
        )
        return {
            key: json.loads(line)
            for key, (_, line, _) in entries.items()
            if key != "__checksum__" and not key.endswith("-bin")
        }

    def story_maps(self, installed, reference):
        """Keep only interaction records for byte-identical map resources."""
        catalogs = ("story_handles", "story_map_events")
        source = {}
        valid = set()
        if (self.root / "map_hashes.json").is_file():
            hashes = json.loads(_read(self.root, "map_hashes.json", 4 * 1024**2))
            source = {
                name: json.loads(_read(self.root, name + ".json", 32 * 1024**2))["tilemaps"]
                for name in catalogs
            }
            valid = {
                key
                for key, sha in hashes.items()
                if isinstance(sha, str)
                and installed.get("Tilemaps/" + key + ".bytes", {}).get("sha256") == sha
                and all(key in source[name] for name in catalogs)
            }
        for name in catalogs:
            subset = {key: source[name][key] for key in sorted(valid)}
            (reference / (name + ".json")).write_text(
                json.dumps({"tilemaps": subset}, separators=(",", ":")), encoding="utf-8"
            )
        return len(valid)
