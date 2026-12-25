# SPDX-License-Identifier: Apache-2.0
"""Client metadata shared by content import, launcher profiles and runtime routing."""

import json
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from guardian_tales.content import regions, versions
from guardian_tales.content.assets import resource_path
from guardian_tales.content.dump_import import inspect_apks
from guardian_tales.content.kr_dump import KoreanSnapshot
from guardian_tales.launcher.setup import check_region
from guardian_tales.runtime.platform import dispatch
from tests.content.test_dump_import import manifest


class ClientBuildTests(unittest.TestCase):
    def test_existing_build_contracts(self):
        for version, code, korean, orbital, pickup in (
            ("3.57.0", 431, False, False, None),
            ("3.58.0", 433, False, True, 7),
            ("3.59.0", 435, True, True, None),
        ):
            with self.subTest(version=version):
                package = "com.kakaogames.gdtskr" if korean else "com.kakaogames.gdts"
                channel = "kr" if korean else "global"
                identity = {
                    "version": version,
                    "version_code": code,
                    "region": "kr" if korean else "eu",
                }
                self.assertEqual(versions.client_identity(version), identity)
                self.assertEqual(versions.package_name(version), package)
                self.assertEqual(versions.app_id(version), "441530" if korean else "422316")
                self.assertEqual(
                    versions.cdn_path(version), "/live/kr/03476" if korean else "/live/global/0491"
                )
                self.assertEqual(
                    versions.initial_zip(version), f"master-{channel}-v{version}.Android.zip"
                )
                self.assertEqual(versions.build_for(version).derive_orbital_floors, orbital)
                self.assertEqual(versions.build_for(version).pickup_collaboration, pickup)
                service = regions.service_key(version)
                self.assertEqual(service, "KakaoKorea" if korean else "KakaoGlobal")
                self.assertEqual(
                    regions.service_timezone(service).utcoffset(None),
                    timedelta(hours=9 if korean else 0),
                )
                client = dict(identity, package=package, region="Korea" if korean else "Europe")
                self.assertEqual(versions.manifest_version({"client": client}), version)
                with self.assertRaises(ValueError):
                    check_region(version, not korean)

    def test_registry_matches_launcher_builds_and_has_unambiguous_apks(self):
        self.assertEqual(versions.BUILDS, {v: b.code for v, b in versions.CLIENTS.items()})
        identities = {(b.distribution.package, b.code) for b in versions.CLIENTS.values()}
        self.assertEqual(len(identities), len(versions.CLIENTS))
        self.assertTrue(versions.is_kr(versions.KR_VERSION))
        self.assertEqual(versions.DEFAULT_VERSION, "3.57.0")
        self.assertEqual(regions.service_key(None), "KakaoGlobal")
        with self.assertRaises(ValueError):
            versions.manifest_version({"client": {"version": "9.99.0"}})

    def test_second_kr_build_with_same_code_as_global(self):
        # Synthetic only. A second package may reuse an existing Android version code.
        version = "9.99.0"
        build = versions.ClientBuild(433, versions.KOREA, "00012")
        self.enterContext(patch.dict(versions.CLIENTS, {version: build}))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        apk = root / "game.apk"
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr(
                "AndroidManifest.xml",
                manifest(version=433, name=version, package="com.kakaogames.gdtskr"),
            )
            archive.writestr("lib/arm64-v8a/libil2cpp.so", b"fixture")
        inspect_apks([apk], expected_version=version)
        with self.assertRaisesRegex(ValueError, "Mismatched"):
            inspect_apks([apk], expected_version="3.58.0")
        check_region(version, True)
        self.assertEqual(regions.service_key(version), "KakaoKorea")
        self.assertEqual(versions.cdn_path("3.59.0"), "/live/kr/03476")
        self.assertEqual(versions.cdn_path("3.58.0"), "/live/global/0491")
        body = {"Version": "v" + version, "Market": "googleplay", "SystemInfo": {"AppId": "441530"}}
        status, result = dispatch("/app-info", body, 10100, version=version)
        self.assertEqual(status, 200)
        info = result["Body"]["AppInfoData"]
        self.assertEqual(info["CdnAddress"], "http://127.0.0.1:18080/live/kr/00012")
        url = info["CdnAddress"] + "/master-kr-v9.99.0/Android.index"
        self.assertEqual(resource_path(url, version), "Android.index")

        source = root / "game/files"
        snapshot = root / ("Offline_" + version)
        for folder in (source, snapshot):
            folder.mkdir(parents=True)
            (folder / "assetbundle-version").write_text("fixture\n" + version)
        metadata = {
            "version": version,
            "request": {"api": "/static-data/get"},
            "host": "kr-api.live.guardiantales.com",
            "body_sha256": "0" * 64,
        }
        (snapshot / "live_api.json").write_text(json.dumps(metadata))
        (snapshot / "app-info.json").write_text(json.dumps(result))
        self.assertEqual(KoreanSnapshot(source, version).root, snapshot)
        info["CdnAddress"] = "http://127.0.0.1:18080/live/kr/03476"
        (snapshot / "app-info.json").write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, "9.99.0"):
            KoreanSnapshot(source, version)
