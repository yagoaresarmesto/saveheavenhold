# SPDX-License-Identifier: Apache-2.0
"""External bootstrap inputs are optional until the matching API is requested."""

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from guardian_tales.client_versions import client_identity
from guardian_tales.content.content_pack import FORMAT
from guardian_tales.content.reference import ReferenceData, compressed_empty_list
from guardian_tales.modes.guild.raid_static import compress, digest
from guardian_tales.rewards.stamina_regen import load_catalog
from guardian_tales.runtime.bootstrap import BootstrapSession, GuestStore, read_json_body
from guardian_tales.runtime.packet_reader import PacketError, parse_packet
from guardian_tales.runtime.protocol import Packet, encode_packet


class ReferenceTests(unittest.TestCase):
    def test_gameplay_catalog_must_match_the_active_content_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference = root / "reference"
            reference.mkdir()
            client = {"version": "3.58.0", "version_code": 433, "region": "eu"}
            (root / "content-manifest.json").write_text(json.dumps({"client": client}))
            path = reference / "stamina_regen_catalog.json"
            catalog = {"client": client, "base_max": 50, "interval_minutes": 10}
            path.write_text(json.dumps(catalog))
            refs = ReferenceData(reference)
            self.assertEqual(load_catalog(refs), catalog)
            catalog["client"] = {"version": "3.57.0", "version_code": 431, "region": "eu"}
            path.write_text(json.dumps(catalog))
            with self.assertRaises(ValueError):
                load_catalog(refs)

    def test_recover_training_only_from_matching_content_and_respect_opt_in(self):
        tables = {
            "heroes": [
                {"Id": 41, "Playable": True, "Rank": 6},
                {"Id": 99, "Playable": False, "Rank": 2},
            ],
            "exps2": {
                "Constants": {"MaxLimitBreak": 5},
                "LevelExps": [{"TotalExps": 37}, {"TotalExps": 111}],
                "MaxLevels": [{"OpenedStageId": 0, "CharacterMaxLevel": {"Default": 2}}],
            },
        }
        lines = []
        for name, value in tables.items():
            raw = json.dumps(value)
            lines.extend([name, raw, "1", digest(raw.encode())])
        body = compress(("\n".join(lines) + "\n").encode())
        filename = "imported_training_catalog.json"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ref = root / "reference"
            ref.mkdir()
            path = ref / "static_data_get.bin"
            path.write_bytes(body)
            self.assertIsNone(ReferenceData(ref).generated_catalog(filename))
            manifest = {
                "format": FORMAT,
                "client": client_identity("3.58.0"),
                "content_id": "custom",
                "references": {
                    path.name: {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
                },
            }
            install = root / "content-manifest.json"
            install.write_text(json.dumps(manifest))
            refs = ReferenceData(ref)
            self.assertIsNone(refs.optional_catalog(filename, 4096))
            policy = refs.generated_catalog(filename)
            self.assertEqual(policy["character_ids"], [41])
            self.assertEqual(policy["experience_by_level"], [0, 37, 111])
            self.assertEqual(policy["myth_ids"], [41])
            self.assertEqual(policy["client"], manifest["client"])
            # Restoring a missing declared policy also works across platform newlines.
            data = (json.dumps(policy, separators=(",", ":")) + "\r\n").encode()
            manifest["references"][filename] = {
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            install.write_text(json.dumps(manifest))
            self.assertEqual(ReferenceData(ref).optional_catalog(filename, 4096), policy)
            manifest["references"][filename]["sha256"] = "0" * 64
            install.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "Restore the matching"):
                ReferenceData(ref).optional_catalog(filename, 4096)
            manifest["references"].pop(filename)
            manifest["content_id"] = "global-3.58.0-device-dump"
            install.write_text(json.dumps(manifest))
            refs = ReferenceData(ref)
            refs.optional_catalog(filename, 4096)["myth_ids"].clear()
            self.assertEqual(refs.optional_catalog(filename, 4096), policy)
            with self.assertRaises(ValueError):
                refs.optional_catalog(filename, 5)
            self.assertFalse((ref / filename).exists())
            # Same length, different bytes. A corrupt stock table cannot recover anything.
            path.write_bytes(bytes([body[0] ^ 1]) + body[1:])
            with self.assertRaisesRegex(ValueError, "differ from the content manifest"):
                refs.optional_catalog(filename, 4096)
            # Authored sidecars have precedence, including their validation errors.
            sidecar = ref / filename
            sidecar.write_text('{"custom":true}')
            self.assertEqual(refs.optional_catalog(filename, 4096), {"custom": True})
            with self.assertRaises(ValueError):
                refs.optional_catalog(filename, 1)
            sidecar.write_text("null")
            with self.assertRaises(ValueError):
                refs.optional_catalog(filename, 4096)

    def test_empty_account_templates_do_not_require_captured_bootstrap_bodies(self):
        with tempfile.TemporaryDirectory() as directory:
            references = ReferenceData(directory)
            self.assertEqual(references.json("new_guest_profile.json")["User"]["Characters"], [])
            with self.assertRaisesRegex(ValueError, "Missing reference file"):
                references.read_bytes("resource_urls.bin")
            with self.assertRaises(ValueError):
                references.read_bytes("../outside.json")

    def test_missing_seed_is_rejected_and_external_body_is_used_without_account_mutation(self):
        with tempfile.TemporaryDirectory() as directory, sqlite3.connect(":memory:") as db:
            store = GuestStore(db, directory)
            session = BootstrapSession(store)
            before = store.account.profile()
            request = parse_packet(
                encode_packet(Packet(0, api="/static-data/in-app-product-ids", sequence_id=1))
            )
            with self.assertRaisesRegex(PacketError, "Missing reference file"):
                session.handle(request)
            (Path(directory) / "product_ids.bin").write_bytes(compressed_empty_list())
            response = session.handle(request)
            self.assertEqual(response.body_type, 2)
            self.assertEqual(read_json_body(parse_packet(encode_packet(response))), [])
            self.assertEqual(store.account.profile(), before)
