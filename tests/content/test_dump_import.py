# SPDX-License-Identifier: Apache-2.0

import hashlib
import importlib.util
import json
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch

from guardian_tales.content import dump_codec, dump_maps
from guardian_tales.content.assets import ResourceLibrary
from guardian_tales.content.content_pack import check
from guardian_tales.content.dump_catalogs import build_catalogs
from guardian_tales.content.dump_import import game_directory, inspect_apks
from guardian_tales.content.kr_dump import REQUIRED
from guardian_tales.content.reference import ReferenceData
from guardian_tales.content.static_tables import MAX_PACKET, compress, digest, korean_wire_body
from guardian_tales.content.versions import (
    KR_VERSION,
    client_identity,
    initial_zip,
    manifest_version,
    package_name,
)
from guardian_tales.launcher.session import imported_apks
from guardian_tales.launcher.setup import content_pending, content_status, install_dump
from guardian_tales.modes.guild.raid_static import decode, records


def encrypted(data, revision=7):
    # Independent fixture writer for the observed stream envelope.
    iv = bytes(range(12)) + bytes(a ^ b for a, b in zip(struct.pack("<i", revision), b"k0ng"))[::-1]
    key = hashlib.sha256(f"kongstudios{revision}".encode()).digest()
    compressor = zlib.compressobj(wbits=-15)
    raw = compressor.compress(data) + compressor.flush()
    n = 16 - len(raw) % 16
    writer = dump_codec.cipher(key, iv).encryptor()
    return iv + writer.update(raw + bytes([n]) * n) + writer.finalize()


def manifest(*, version=431, name="3.57.0", package="com.kakaogames.gdts", split="", utf8=True):
    attrs = {"package": package, "versionCode": version}
    attrs["split" if split else "versionName"] = split or name
    strings = ["manifest", *attrs, *(v for v in attrs.values() if isinstance(v, str))]
    pool, offsets = b"", []
    for s in strings:
        offsets.append(len(pool))
        encoded = s.encode("utf-8" if utf8 else "utf-16-le")
        pool += (
            (bytes([len(s), len(encoded)]) if utf8 else struct.pack("<H", len(s)))
            + encoded
            + (b"\0" if utf8 else b"\0\0")
        )
    start = 28 + 4 * len(strings)
    chunk = (
        struct.pack(
            "<HHI5I", 1, 28, start + len(pool), len(strings), 0, 0x100 if utf8 else 0, start, 0
        )
        + struct.pack("<" + "I" * len(strings), *offsets)
        + pool
    )
    values = b""
    for k, v in attrs.items():
        values += struct.pack(
            "<IIIHBBI",
            0xFFFFFFFF,
            strings.index(k),
            0xFFFFFFFF,
            8,
            0,
            3 if isinstance(v, str) else 0x10,
            strings.index(v) if isinstance(v, str) else v,
        )
    element = (
        struct.pack("<HHIII", 0x102, 16, 36 + len(values), 1, 0xFFFFFFFF)
        + struct.pack("<II6H", 0xFFFFFFFF, 0, 20, 20, len(attrs), 0, 0, 0)
        + values
    )
    return struct.pack("<HHI", 3, 8, 8 + len(chunk) + len(element)) + chunk + element


def fixture(root, version="3.57.0", code=431):
    dump = root / "dump"
    files = dump / "game/com.kakaogames.gdts/files"
    static = files / "static_data"
    static.mkdir(parents=True)
    (files / "assetbundle-version").write_text(f"hash\n{version}")
    table_values = {
        k: []
        for k in (
            "heroes",
            "items",
            "exps2",
            "constants",
            "chapterdata",
            "stages",
            "quests",
            "stagemetaitem",
        )
    }
    for name, value in table_values.items():
        (static / name).write_bytes(encrypted(json.dumps(value).encode()))
    (static / "strings-bin-enUS").write_bytes(encrypted(b"k1ng fixture"))
    (files / "KpUser.dat").write_text("private-account-token")
    data = b"public APK resource"
    name = "AssetBundles/Android/Android"
    (files / "Android.index").write_bytes(
        encrypted(
            f"{name}\t{hashlib.sha1(data).hexdigest()}\t{len(data)}\t2026-01-01T00:00:00Z\n".encode(),
            0,
        )
    )
    apk = dump / "apk"
    apk.mkdir()
    base, native = apk / "base.apk", apk / "split.apk"
    with zipfile.ZipFile(base, "w") as archive:
        archive.writestr("AndroidManifest.xml", manifest(version=code, name=version))
        archive.writestr("assets/" + name, data)
        archive.writestr(
            "assets/bin/Data/Managed/Resources/mscorlib.dll-resources.dat", b"metadata"
        )
    with zipfile.ZipFile(native, "w") as archive:
        archive.writestr("AndroidManifest.xml", manifest(version=code, split="config.arm64_v8a"))
        archive.writestr("lib/arm64-v8a/libil2cpp.so", b"library")
    return dump, files, [base, native]


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "Install the dump-import extra")
class DumpCodecTests(unittest.TestCase):
    def test_static_envelope_checks_revision_padding_and_complete_stream(self):
        original = b'{"fixture":true}'
        self.assertEqual(dump_codec.decrypt(encrypted(original)), (7, original))
        data = bytearray(encrypted(original))
        data[-1] ^= 0x55
        with self.assertRaises(ValueError):
            dump_codec.decrypt(bytes(data))
        with self.assertRaises(ValueError):
            dump_codec.decrypt(encrypted(original)[:-1])
        with patch.object(dump_codec, "MAX_DECODED", 100):
            with self.assertRaises(ValueError):
                dump_codec.decrypt(encrypted(b"x" * 1000))

    def test_binary_manifest_supports_both_string_encodings(self):
        for utf8 in (True, False):
            self.assertEqual(dump_codec.apk_manifest(manifest(utf8=utf8))["versionCode"], 431)
        bad = bytearray(manifest())
        struct.pack_into("<I", bad, 12, 0xFFFFFFFF)
        with self.assertRaises(ValueError):
            dump_codec.apk_manifest(bytes(bad))

    def test_metadata_rejects_unrecognized_layout_without_executing_code(self):
        with self.assertRaises(ValueError):
            dump_codec.apk_metadata(b"x" * 512, b"native" * 100)

    def test_metadata_finds_the_key_in_the_supplied_library(self):
        raw = bytearray(512)
        struct.pack_into("<4I", raw, 8, 256, 8, 264, 4)
        struct.pack_into("<II", raw, 256, 4, 0)
        raw[264:268] = b"test"
        key = hashlib.sha512(b"fixture metadata key").digest()[:40]
        resource = (
            b"x" * 512
            + bytes(c ^ key[i % 40] for i, c in enumerate(raw))
            + struct.pack("<I", 512 ^ int.from_bytes(key[:4], "little"))
        )
        strings, ivs = dump_codec.apk_metadata(
            resource, b"native-prefix" + key + b"native-suffix" * 20
        )
        self.assertEqual(strings, ["test"])
        self.assertEqual(ivs, [])

    def test_story_handles_and_rewards_are_reconstructed_from_map_properties(self):
        data = (
            b"KONG" + struct.pack("<IIfffI", 16, 10, 1, 1, 1, 0) + b"\0\0\0" + struct.pack("<I", 2)
        )
        for kind, name in [(5, b"chest"), (7, b"door")]:
            data += struct.pack("<BI", kind, 2) + b"\0" + bytes([len(name)]) + name
        for value in [
            {"FieldObjectBehaviour": {"Items": [{"ItemId": 123, "Amount": 2}]}},
            {"Interactable": {"ClearExit": True, "MoveStage": {"OpenStageName": "next"}}},
        ]:
            text = json.dumps(value, separators=(",", ":")).encode()
            payload = bytes([len(text)]) + text
            data += b"\x11Tilemaps.TileProp" + struct.pack("<III", len(payload) + 8, 3, 1) + payload
        result = dump_maps.catalog(data)
        self.assertEqual(
            result["events"],
            {"boxes": {"chest": [{"ItemSpecId": 123, "Amount": 2}]}, "exits": {"door": "next"}},
        )


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "Install the dump-import extra")
class DumpInstallationTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("lz4"), "Install the static-data extra")
    def test_large_startup_tables_keep_the_native_block_length_and_data(self):
        raw = b"item\n[]\n1\n" * (MAX_PACKET // 10 + 1)
        self.assertGreater(len(raw), MAX_PACKET)
        body = compress(raw)
        self.assertEqual(struct.unpack("<I", body[-4:])[0], len(raw))
        self.assertEqual(decode(body), raw)

    def test_korean_dump_import_uses_checked_public_tables_and_matching_maps(self):
        import base64

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = package_name(KR_VERSION)
            directory = root / package
            offline = root / ("Offline_" + KR_VERSION)
            offline.mkdir()
            files = directory / "files"

            def put(folder, name, data):
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)

            for name in (
                "Android.index",
                "patch-index",
                "AssetBundles/Android/Android",
                "AssetBundles/Android/ui/lobby",
                "Tilemaps/same.bytes",
                "Tilemaps/changed.bytes",
                "GameScript/script",
                "static_data/monsters-bin",
                "static_data/strings-bin-enUS",
            ):
                put(files, name, b"opaque")
            title = "Title/touch_to_start_frFR.png"
            put(files, title, b"localized title")
            for folder in (files, offline):
                put(folder, "assetbundle-version", b"fixture\n3.59.0")
            for name in ("strings-bin-enUS", "monsters-bin"):
                put(directory / "cache", name, b"k1ngdata")
            put(offline, "static_data/strings-bin-koKR", b"ko")
            put(offline, "static_data/strings-bin-frFR", b"fr")
            apks = []
            for kind in ("", "config.arm64_v8a"):
                path = directory / ((kind or "base") + ".apk")
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr(
                        "AndroidManifest.xml",
                        manifest(version=435, name=KR_VERSION, package=package, split=kind),
                    )
                    if kind:
                        archive.writestr("lib/arm64-v8a/libil2cpp.so", b"fixture")
                apks.append(path)
            rows = []
            for name in sorted(REQUIRED):
                raw = b"k1ngdata" if name.endswith("-bin") else b"[]"
                content = base64.b64encode(raw) if name.endswith("-bin") else raw
                rows.append(b"\n".join((name.encode(), content, b"1", digest(raw).encode())))
            original = b"\n\n".join(rows) + b"\n\n\n\n"
            body = compress(original)
            put(offline, "static_data_get.bin", body)
            meta = {
                "version": KR_VERSION,
                "host": "kr-api.live.guardiantales.com",
                "request": {"api": "/static-data/get"},
                "body_sha256": hashlib.sha256(body).hexdigest(),
            }
            put(offline, "live_api.json", json.dumps(meta).encode())
            info = {
                "ForceUpdateVersion": "v3.59.0",
                "CdnAddress": "http://patch.live.guardiantales.com/live/kr/03476",
            }
            put(offline, "app-info.json", json.dumps({"Body": {"AppInfoData": info}}).encode())
            hashes = {"same": hashlib.sha256(b"opaque").hexdigest(), "changed": "0" * 64}
            put(offline, "map_hashes.json", json.dumps(hashes).encode())
            for name in ("story_handles", "story_map_events"):
                put(offline, name + ".json", b'{"tilemaps":{"same":[],"changed":[]}}')
            content = root / "profile/client-data"
            with patch("guardian_tales.content.dump_catalogs.build_catalogs") as build:
                with self.assertRaisesRegex(ValueError, "KR files do not match"):
                    install_dump(directory, apks, content, expected_kr=False)
                self.assertFalse(content.exists())
                report = install_dump(directory, apks, content, expected_kr=True)
            self.assertEqual(build.call_args.kwargs["version"], KR_VERSION)
            self.assertEqual(report["story_maps"], 1)
            self.assertEqual(report["content_id"], "kr-3.59.0-device-dump")
            self.assertEqual(
                ReferenceData(content / "reference").client, client_identity(KR_VERSION)
            )
            resources = content / "resources/files"
            with zipfile.ZipFile(resources / initial_zip(KR_VERSION)) as archive:
                self.assertEqual(archive.read(title), b"localized title")
            library = ResourceLibrary([resources])
            path, _ = library.lookup("/live/kr/03476/master-kr-v3.59.0/" + title)
            self.assertEqual(path.read_bytes(), b"localized title")
            for locale in ("koKR", "frFR"):
                localized = content / "resources/files/static_data" / ("strings-bin-" + locale)
                self.assertEqual(localized.read_bytes(), locale[:2].encode())
            self.assertEqual(check(content)["result"], "PASS")
            _, parsed = records(decode((content / "reference/static_data_get.bin").read_bytes()))
            self.assertEqual(set(parsed), REQUIRED)
            installed = (content / "reference/static_data_get.bin").read_bytes()
            self.assertEqual(decode(korean_wire_body(installed)), original)
            put(offline, "static_data_get.bin", body + b"changed")
            with self.assertRaisesRegex(ValueError, "differs from its capture"):
                install_dump(directory, apks, content, replace=True)
            self.assertEqual(check(content)["result"], "PASS")

    def test_korean_manifest_rejects_global_region_or_package(self):
        for field, value in (
            ("region", "eu"),
            ("package", "com.kakaogames.gdts"),
            ("version_code", 433),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                manifest_version({"client": {**client_identity(KR_VERSION), field: value}})

    def test_build_433_dump_uses_matching_resources_apks_and_initial_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dump, files, apks = fixture(root, "3.58.0", 433)
            old_dump, _, older_apks = fixture(root / "old")
            content = root / "profile/client-data"
            with self.assertRaisesRegex(ValueError, "Mismatched game files"):
                install_dump(dump, [apks[0], older_apks[1]], content)
            (files / "assetbundle-version").write_text("hash\n3.57.0")
            with self.assertRaisesRegex(ValueError, "Mismatched game files"):
                install_dump(dump, apks, content)
            self.assertFalse(content.exists())
            (files / "assetbundle-version").write_text("hash\n3.58.0")
            with (
                patch.object(dump_codec, "apk_metadata", return_value=([], [])),
                patch("guardian_tales.content.dump_catalogs.build_catalogs"),
            ):
                install_dump(old_dump, older_apks, content)
                state = content.parent / "state/server.sqlite3"
                state.parent.mkdir()
                state.write_bytes(b"existing account")
                report = install_dump(dump, apks, content, replace=True)
            self.assertEqual(state.read_bytes(), b"existing account")
            self.assertFalse(
                (content / "resources/files/master-global-v3.57.0.Android.zip").exists()
            )
            self.assertEqual(report["content_id"], "global-3.58.0-device-dump")
            client = json.loads((content / "content-manifest.json").read_text())["client"]
            self.assertEqual((client["version"], client["version_code"]), ("3.58.0", 433))
            self.assertTrue(
                (content / "resources/files/master-global-v3.58.0.Android.zip").is_file()
            )
            self.assertEqual(check(content)["result"], "PASS")

    def test_generated_upgrade_and_summon_catalogs_are_accepted_by_the_backend(self):
        from guardian_tales.heroes.imported_training import load_catalog as training
        from guardian_tales.inventory.weapon_engrave import load_catalog as engraving
        from guardian_tales.inventory.weapon_limit_break import load_catalog as limit_break
        from guardian_tales.summons.summon_draw import load_draw_catalog

        heroes = [
            {"Id": i, "OriginId": i, "Rank": rank, "Playable": True, "SummonCategory": category}
            for i, rank, category in [(1, 0, "Normal"), (2, 1, "Story"), (3, 2, "Unique")]
        ]
        heroes.append({"Id": 20003, "OriginId": 3, "Rank": 6, "Playable": True})
        levels = [{"TotalExps": (i + 1) * 100, "MaterialExp0": i + 10} for i in range(220)]
        tables = {
            "heroes": heroes,
            "knowledgecollection": {
                "HeroKnowledge": [{"Id": 7, "OriginId": 3, "Type": "Get", "Value": 1}]
            },
            "missions": {
                "BeginnerMission": [
                    {
                        "Id": 8,
                        "Type": "SummonCharacter",
                        "Rewards": [{"ItemId": 120003, "Amount": 2}],
                    }
                ]
            },
            "items": [
                {
                    "Id": 9010014,
                    "Type": "weapon",
                    "Rarity": 4,
                    "OriginRarity": 4,
                    "EngraveRandomOptions": [{"OptionId": 101, "Level": 12}],
                },
                {"Id": 120003, "Type": "limitbreakhammer", "Rarity": 3},
                {"Id": 100000, "Type": "enhancehammer", "Rarity": 0, "Level": 4},
            ],
            "constants": {
                "SummonDuplicatedNormalCharacter": 1,
                "SummonDuplicatedStoryCharacter": 8,
                "SummonDuplicatedUniqueCharacter": 50,
                "GemsForSummon": 123,
                "GemsForSummonTen": 1111,
                "StaminaGemChargeAmount": 50,
                "StaminaGemChargePrices": [100],
                "MaxStamina": 3000,
                "MaxStaminaDefault": 63,
                "StaminaChargeInterval": 10,
            },
            "exps2": {
                "LevelExps": levels,
                "MaxLevels": [{"OpenedStageId": 1, "CharacterMaxLevel": {"Default": 99}}],
                "Constants": {"MaxLimitBreak": 5},
            },
            "weaponenhance": {
                "LevelExps": levels,
                "Constants": {
                    "WeaponMaxLimitBreak": 5,
                    "WeaponLimitBreakCoef": 3,
                    "WeaponMythCoef": 20,
                    "WeaponEngraveCoef": 15,
                    "WeaponEngravingCeiling": 5,
                },
            },
            "guardianlevel": {
                "Constants": {
                    "SkillResetResource": 70003,
                    "SkillResetCost": 300,
                    "SkillResetCoolTime": 86400,
                }
            },
            "lobbyvillage": {
                "Constants": {
                    "DefaultMaxSP": 0,
                    "RarityProductionBonus": [5, 10, 15],
                    "SpecializationMatchBonus": 10,
                }
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "reference"
            directory.mkdir()
            build_catalogs(tables, directory)
            refs = ReferenceData(directory)
            self.assertEqual(training(refs)["myth_ids"], [20003])
            knowledge = refs.json("imported_hero_knowledge_catalog.json")
            self.assertEqual(
                knowledge["experience_by_level"], training(refs)["experience_by_level"]
            )
            self.assertEqual(knowledge["heroes"]["20003"], {"origin_id": 3, "rank": 6})
            self.assertEqual(knowledge["client"], refs.client)
            self.assertEqual(
                refs.json("beginner_mission_catalog.json"),
                {
                    "missions": {
                        "8": {
                            "summon_count": 1,
                            "rewards": [{"item_id": 120003, "amount": 2, "storage": "stackable"}],
                        }
                    }
                },
            )
            self.assertEqual(load_draw_catalog(refs)["gem_costs"], {"1": 123, "10": 1111})
            self.assertEqual(
                engraving(refs)["weapons"]["9010014"]["options"], [{"OptionId": 101, "Level": 12}]
            )
            self.assertEqual(limit_break(refs)["weapons"]["9010014"], 4)
            self.assertEqual(
                refs.json("weapon_enhance_debug_catalog.json")["hammer_exp"]["100000"], 14
            )
            (directory.parent / "content-manifest.json").write_text(
                json.dumps({"client": {"version": "3.58.0", "version_code": 433}})
            )
            refs = ReferenceData(directory)
            with self.assertRaises(ValueError):
                training(refs)
            build_catalogs(tables, directory, version="3.58.0")
            self.assertEqual(training(refs)["client"], refs.client)
            self.assertEqual(limit_break(refs)["weapons"]["9010014"], 4)

    def test_installs_without_a_pack_and_preserves_account_and_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dump, files, apks = fixture(root)
            content = root / "profile/local/client-data"
            state = content.parent / "state/server.sqlite3"
            state.parent.mkdir(parents=True)
            state.write_bytes(b"existing account")
            before = {p: p.read_bytes() for p in files.rglob("*") if p.is_file()}
            with (
                patch.object(dump_codec, "apk_metadata", return_value=([], [])),
                patch("guardian_tales.content.dump_catalogs.build_catalogs"),
            ):
                report = install_dump(dump, apks, content)
            self.assertEqual(report["result"], "PASS")
            self.assertTrue(content_status(content))
            self.assertEqual(check(content)["result"], "PASS")
            self.assertEqual(state.read_bytes(), b"existing account")
            self.assertTrue(all(p.read_bytes() == value for p, value in before.items()))
            self.assertFalse(any(content.rglob("KpUser*")))
            with zipfile.ZipFile(
                content / "resources/files/master-global-v3.57.0.Android.zip"
            ) as archive:
                self.assertIn("AssetBundles/Android/Android", archive.namelist())
            _, tables = records(decode((content / "reference/static_data_get.bin").read_bytes()))
            self.assertIn("__checksum__", tables)
            self.assertEqual(len(imported_apks(content)), 2)
            (content / "installers/000.apk").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                imported_apks(content)
            with self.assertRaises(ValueError):
                check(content)
            with self.assertRaisesRegex(ValueError, "already has content"):
                install_dump(dump, apks, content)

    def test_missing_resource_rolls_back_without_creating_a_ready_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dump, files, apks = fixture(root)
            (files / "Android.index").write_bytes(
                encrypted(b"Assets/missing.png\t" + b"0" * 40 + b"\t1\tdate\n")
            )
            content = root / "profile/client-data"
            with self.assertRaisesRegex(ValueError, "missing required resource"):
                install_dump(dump, apks, content)
            self.assertFalse(content.exists())
            self.assertFalse(content.with_name(".client-data-import").exists())

    def test_dump_replacement_checks_new_files_before_switching_installers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dump, files, apks = fixture(root)
            content = root / "profile/client-data"
            with (
                patch.object(dump_codec, "apk_metadata", return_value=([], [])),
                patch("guardian_tales.content.dump_catalogs.build_catalogs"),
            ):
                install_dump(dump, apks, content)
                state = content.parent / "state/server.sqlite3"
                state.parent.mkdir()
                state.write_bytes(b"existing account")
                original_apks = [Path(p).read_bytes() for p in imported_apks(content)]
                with zipfile.ZipFile(apks[0], "a") as archive:
                    archive.writestr("assets/new.txt", b"updated APK")
                index = files / "Android.index"
                original_index = index.read_bytes()
                index.write_bytes(encrypted(b"Assets/missing.png\t" + b"0" * 40 + b"\t1\tdate\n"))
                with self.assertRaisesRegex(ValueError, "missing required resource"):
                    install_dump(dump, apks, content, replace=True)
                self.assertEqual(check(content)["result"], "PASS")
                self.assertEqual(
                    [Path(p).read_bytes() for p in imported_apks(content)], original_apks
                )
                self.assertEqual(
                    (content / "resources/files/Android.index").read_bytes(), original_index
                )
                self.assertEqual(state.read_bytes(), b"existing account")
                self.assertFalse(content_pending(content))

                index.write_bytes(original_index)
                updated_apks = [path.read_bytes() for path in apks]
                report = install_dump(dump, apks, content, replace=True)
                self.assertEqual(report["result"], "PASS")
                self.assertEqual(check(content)["result"], "PASS")
                self.assertEqual(
                    [Path(p).read_bytes() for p in imported_apks(content)], updated_apks
                )
                self.assertEqual(state.read_bytes(), b"existing account")

    def test_detects_layouts_and_rejects_ambiguous_or_regional_dumps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dump, files, _ = fixture(root)
            self.assertEqual(game_directory(dump), files.resolve())
            self.assertEqual(game_directory(files), files.resolve())
            self.assertEqual(game_directory(files.parent), files.resolve())
            wrapped = dump / "com.kakaogames.gdts/com.kakaogames.gdts/files"
            wrapped.parent.mkdir(parents=True)
            files.rename(wrapped)
            self.assertEqual(game_directory(dump), wrapped.resolve())
            target = dump / "Android/data/com.kakaogames.gdts/files"
            target.parent.mkdir(parents=True)
            wrapped.rename(target)
            self.assertEqual(game_directory(dump), target.resolve())
            regional = target.parent.with_name("com.kakaogames.gdtskr")
            target.parent.rename(regional)
            with self.assertRaisesRegex(ValueError, "regional"):
                game_directory(dump)

    def test_apk_version_package_and_split_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, _, apks = fixture(root)
            self.assertEqual(inspect_apks(apks)[1], apks[0].resolve())
            for args in ({"version": 433}, {"package": "com.kakaogames.gdtskr"}):
                wrong = root / "wrong.apk"
                with zipfile.ZipFile(wrong, "w") as archive:
                    archive.writestr("AndroidManifest.xml", manifest(**args))
                with self.assertRaisesRegex(ValueError, "Unsupported APK"):
                    inspect_apks([wrong])
            with self.assertRaisesRegex(ValueError, "ARM64"):
                inspect_apks(apks[:1])
            with self.assertRaisesRegex(ValueError, "only once"):
                inspect_apks([*apks, apks[0]])
