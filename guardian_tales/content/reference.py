# SPDX-License-Identifier: Apache-2.0
"""Separate reconstructed templates from optional external client data."""

import hashlib
import json
import os
import struct
from functools import cached_property, lru_cache
from pathlib import Path

from guardian_tales.client_versions import DEFAULT_VERSION, client_identity, manifest_version
from guardian_tales.runtime.packet_reader import MAX_PACKET

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = PACKAGE_ROOT / "templates"


def default_cert_dir():
    return Path(os.environ.get("GT_CERT_DIR", "local/tls"))


def compressed_empty_list():
    """Literal-only raw LZ4 block containing [], followed by decoded length."""
    return b"\x20[]" + struct.pack("<I", 2)


@lru_cache(maxsize=32)
def _derived_json(path, stamp, size, digest, name, version):
    from guardian_tales.modes.guild.raid_static import source_tables

    from .dump_catalogs import derive_catalog

    body = path.read_bytes()
    if len(body) != size or hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("Installed static tables differ from the content manifest")
    value = derive_catalog(name, source_tables(body), version)
    return json.dumps(value, separators=(",", ":")) if value is not None else None


class ReferenceData:
    def __init__(self, directory=None):
        self.directory = Path(directory or os.environ.get("GT_REFERENCE_DIR", "local/reference"))

    @cached_property
    def content_manifest(self):
        path = self.directory.parent / "content-manifest.json"
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        manifest_version(manifest)
        return manifest

    @cached_property
    def client_version(self):
        return manifest_version(self.content_manifest) if self.content_manifest else DEFAULT_VERSION

    @cached_property
    def release_version(self):
        return tuple(map(int, self.client_version.split(".")))

    @property
    def client(self):
        return client_identity(self.client_version)

    def read_bytes(self, name):
        if Path(name).name != name:
            raise ValueError("Reference files must have a simple filename")
        external = self.directory / name
        if external.is_file():
            return external.read_bytes()
        builtin = TEMPLATES / name
        if builtin.is_file():
            return builtin.read_bytes()
        raise ValueError(
            f"Missing reference file: {name}. Configure --reference-dir; see docs/reference-data.md."
        )

    def json(self, name):
        return json.loads(self.read_bytes(name).decode("utf-8"))

    def _derived_json(self, filename):
        from .content_pack import FORMAT, validate_metadata
        from .dump_catalogs import CATALOG_SOURCES

        name = filename.removesuffix("_catalog.json")
        manifest = self.content_manifest
        if (
            filename != name + "_catalog.json"
            or name not in CATALOG_SOURCES
            or manifest.get("format") != FORMAT
        ):
            return None
        declared = manifest.get("references", {})
        meta = declared.get("static_data_get.bin") if isinstance(declared, dict) else None
        if meta is None:
            return None
        validate_metadata(meta)
        path = self.directory / "static_data_get.bin"
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        if info.st_size != meta["bytes"] or not 5 <= info.st_size <= MAX_PACKET:
            raise ValueError("Installed static tables differ from the content manifest")
        return _derived_json(
            path.resolve(),
            info.st_mtime_ns,
            info.st_size,
            meta["sha256"],
            name,
            self.client_version,
        )

    def generated_catalog(self, filename):
        """Reconstruct a supported sidecar from this installation's verified stock tables."""
        raw = self._derived_json(filename)
        return json.loads(raw) if raw is not None else None

    def matches_dump_reference(self, filename, raw):
        manifest = self.content_manifest
        if manifest.get("content_id") != f"global-{self.client_version}-device-dump":
            return False
        return manifest.get("references", {}).get(filename) == {
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }

    def optional_catalog(self, filename, max_bytes):
        """Prefer the installed sidecar. Recover a missing one without modifying the pack."""
        if Path(filename).name != filename:
            raise ValueError("Reference files must have a simple filename")
        path = self.directory / filename
        if path.exists():
            if not path.is_file() or path.stat().st_size > max_bytes:
                raise ValueError(f"Invalid size or file type for {filename}")
            value = json.loads(path.read_bytes())
            if not isinstance(value, dict):
                raise ValueError(f"Invalid catalog object in {filename}")
            return value
        raw = self._derived_json(filename)
        if raw is None:
            return None
        if len(raw.encode("utf-8")) > max_bytes:
            raise ValueError(f"Generated catalog exceeds the size limit for {filename}")
        manifest = self.content_manifest
        if manifest.get("content_id") != f"global-{self.client_version}-device-dump":
            declared = manifest["references"].get(filename)
            needs_opt_in = filename in {
                "summon_draw_catalog.json",
                "imported_training_catalog.json",
                "village_gift_mock_catalog.json",
                "village_obstacle_mock_catalog.json",
            }
            if declared is None and needs_opt_in:
                return None
            if declared is not None and (
                needs_opt_in or filename.endswith("challenge_mission_catalog.json")
            ):
                # A curated pack can supply different prices, milestones or reward storage.
                for newline in ("\n", "\r\n"):
                    body = (raw + newline).encode()
                    if declared == {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}:
                        break
                else:
                    raise ValueError(
                        f"Restore the matching {filename} from the installed content pack"
                    )
        return json.loads(raw)
