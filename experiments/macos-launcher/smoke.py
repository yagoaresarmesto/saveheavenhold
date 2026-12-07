# SPDX-License-Identifier: Apache-2.0
"""Run against the extracted .app, outside the checkout, on an arm64 Mac."""

import json
import platform
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from UnityPy.export.Texture2DConverter import astc

from guardian_tales.runtime.client_cert import generate, prepare_server_tls


def check_apks_install(folder):
    from session import PACKAGE, install_game

    archive = folder / "test.apks"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("base.apk", b"base")
        bundle.writestr("split_config.arm64_v8a.apk", b"split")

    with patch("session.LocalDevice") as local_device, patch("session.subprocess.run") as run:
        device = local_device.return_value
        device.server = ["adb", "-H", "127.0.0.1", "-P", "5037"]
        device.transport = "7"
        run.return_value = subprocess.CompletedProcess([], 0, stdout="Success\n", stderr="")
        for listing in (b"", f"package:{PACKAGE}.other\n".encode()):
            run.reset_mock()
            device.call.reset_mock()
            device.call.return_value = listing
            install_game("adb", "127.0.0.1:16448", archive)
            device.call.assert_called_once_with(
                "shell", "pm", "list", "packages", "--user", "current", PACKAGE
            )
            run.assert_called_once()
            args = run.call_args.args[0]
            assert args[:-2] == [*device.server, "-t", "7", "install-multiple", "--pkg", PACKAGE]
            assert [Path(path).name for path in args[-2:]] == ["0.apk", "1.apk"]

        base = str(folder / "base.apk")
        split = str(folder / "split_config.arm64_v8a.apk")
        device.call.return_value = b""
        for paths, action in (
            ((base,), "install"),
            ((base, split), "install-multiple"),
        ):
            run.reset_mock()
            device.inspect.reset_mock()
            install_game("adb", "127.0.0.1:16448", paths)
            run.assert_called_once()
            assert run.call_args.args[0] == [
                *device.server,
                "-t",
                "7",
                action,
                "--pkg",
                PACKAGE,
                *paths,
            ]
            device.inspect.assert_called_once_with()

        run.reset_mock()
        try:
            install_game("adb", "127.0.0.1:16448", (archive, split))
        except ValueError as error:
            assert "Choose one .apks archive" in str(error)
        else:
            raise AssertionError("A mixed package selection should be rejected.")
        run.assert_not_called()

        run.reset_mock()
        device.inspect.reset_mock()
        device.call.return_value = f"package:{PACKAGE}\n".encode()
        assert "already installed" in install_game("adb", "127.0.0.1:16448", archive)
        device.inspect.assert_called_once_with()
        run.assert_not_called()


def check_play_button(preview):
    from session import PACKAGE

    def wait_for(condition):
        deadline = time.monotonic() + 8
        while not condition():
            assert time.monotonic() < deadline, preview.play_status.label.cget("text")
            preview.root.update()
            time.sleep(0.02)

    with (
        patch("preview.mumu_adb", return_value="adb"),
        patch("preview.messagebox.askokcancel", return_value=True),
        patch.object(preview.session, "start_mumu") as start,
        patch("session.LocalDevice") as device_type,
        patch.object(preview.session, "handshake_count", return_value=6) as count,
    ):
        device = device_type.return_value
        device.serial = "127.0.0.1:16448"
        component = f"{PACKAGE}/.Game"
        device.call.side_effect = [(component + "\n").encode(), b"Status: ok\n"]

        def ready(adb, serial, report):
            assert adb == "adb" and serial == device.serial
            preview.session.initial_handshakes = 6
            preview.session.game_device = device
            preview.session.panel_port = 17658

        start.side_effect = ready
        preview.start_button.invoke()
        wait_for(lambda: not preview.busy and device.call.call_count == 2)
        assert device.call.call_args.args[-2:] == ("-n", component)
        assert "opened" in preview.play_status.label.cget("text")
        wait_for(lambda: "Waiting" in preview.connection_label.cget("text"))
        count.return_value = 7
        wait_for(lambda: preview.connection_label.cget("text") == "Local game handshake received.")
        preview.session.stop()
        preview.render()
        assert not preview.connection_label.winfo_manager()


def check_project_session(preview, folder):
    from session import SessionIssue

    check = TestCase()
    session = preview.session
    proj = folder / "existing-project"
    record = proj / "local/mac-play-session/session.json"
    record.parent.mkdir(parents=True)
    preview.set_project(proj)
    with check.assertRaisesRegex(ValueError, "inactive"):
        session.attach_project(proj, "adb", "127.0.0.1:16448")
    bridge = {
        "active": True,
        "ready": True,
        "identity": ["mumu-mac", "device-a"],
        "cdn_port": 18081,
    }
    record.write_text(json.dumps(bridge))
    with (
        patch("session.active_services") as leases,
        patch.object(
            session,
            "backend_health",
            return_value={"imported_account": True, "counters": {"handshakes": 4}},
        ),
        patch("session.HTTPConnection") as http,
        patch("session.LocalDevice") as device_class,
        patch.object(session, "spawn") as spawn,
    ):
        leases.side_effect = lambda kind, scope: (
            [(10100, "a", folder / "game.ready")]
            if kind == "game" and scope == proj / "local/state/server.sqlite3"
            else (
                [(18081, "b", folder / "cdn.ready")]
                if kind == "cdn" and scope == proj / "local/client-data"
                else []
            )
        )
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.getheader.return_value = "32"
        device = device_class.return_value
        device.identity.return_value = "other"
        with check.assertRaisesRegex(ValueError, "Select the MuMu instance"):
            session.attach_project(proj, "adb", "127.0.0.1:16448")
        for identity in ("device-a", "new-device-b"):
            bridge["identity"][1] = identity
            record.write_text(json.dumps(bridge))
            device.identity.return_value = identity
            session.attach_project(proj, "adb", "127.0.0.1:16448")
            session.ensure_alive()
            assert session.game_device is device and session.initial_handshakes == 4
            preview.render()
            assert str(preview.stop_button.cget("text")) == "Disconnect"
            assert preview.selector.instate(["disabled"])
            preview.stop_button.invoke()
            assert session.project is None and session.game_device is None
            assert json.loads(record.read_text()) == bridge
        session.attach_project(proj, "adb", "127.0.0.1:16448")
        record.write_text(json.dumps({"active": False}))
        with check.assertRaisesRegex(SessionIssue, "ended"):
            session.ensure_alive()
        session.stop()
        spawn.assert_not_called()
    preview.set_project(None)


def check_instance_list(folder):
    from session import mumu_instances, open_instance

    app = folder / "test-mumu.app"
    tool = app / "Contents/MacOS/mumutool"
    tool.parent.mkdir(parents=True)
    tool.touch()
    rows = [
        {"index": 4, "name": "New", "bundle_path": "/new", "state": "stopped"},
        {"index": 2, "name": "Original", "bundle_path": "/original", "adb_port": 16448},
    ]
    with patch(
        "session.subprocess.check_output",
        return_value=json.dumps({"errcode": 0, "return": {"results": rows}}),
    ):
        assert mumu_instances(app) == [
            (2, "Original", "/original", "127.0.0.1:16448"),
            (4, "New", "/new", None),
        ]
    with patch("session.mumu_instances") as discover, patch("session.subprocess.run") as run:
        discover.side_effect = [[(4, "New", "/new", None)], [(4, "New", "/new", "127.0.0.1:27400")]]
        assert open_instance(app, 4, "/new") == "127.0.0.1:27400"
        assert run.call_args.args[0] == [tool, "open", "4"]
        run.reset_mock()
        discover.side_effect = [[(4, "Replacement", "/elsewhere", None)]]
        with TestCase().assertRaisesRegex(ValueError, "changed"):
            open_instance(app, 4, "/new")
        run.assert_not_called()


def main():
    app = Path(sys.argv[1]).resolve()
    resources = app / "Contents/Resources"
    assert platform.machine() == "arm64"
    assert Path(sys.executable).resolve().is_relative_to(resources)
    # A worker can report a startup error while its parent still holds stdin open.
    with subprocess.Popen(
        [
            sys.executable,
            "-m",
            "guardian_tales.launcher.worker",
            "android-bridge",
            "mac",
            "check",
            "--serial",
            "invalid",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=resources,
    ) as worker:
        try:
            assert worker.wait(timeout=10) == 2
        finally:
            if worker.poll() is None:
                worker.kill()
        assert b"Use the exact local ADB serial" in worker.stdout.read()
    sys.path.insert(0, str(resources))
    from preview import Preview
    from session import default_mumu_app, endpoint, endpoints, mumu_adb

    assert endpoint("16448") == "127.0.0.1:16448"
    with patch(
        "session.subprocess.check_output",
        return_value=(
            "List of devices attached\n127.0.0.1:16448 device\nUSB123 device\nemulator-5554 offline\n"
        ),
    ):
        assert endpoints("adb") == ["127.0.0.1:16448"]
    block = bytes.fromhex("fcfdffffffffffffffff00000000ffff")
    assert astc(block, 4, 4, (4, 4)).getpixel((0, 0)) == (255, 0, 0, 255)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        check_apks_install(folder)
        check_instance_list(folder)
        system_apps = folder / "Applications"
        user_apps = folder / "User" / "Applications"
        (system_apps / "MuMuPlayer.app").mkdir(parents=True)
        mumu = user_apps / "MuMuPlayer Pro.app"
        adb = mumu / "Contents/MacOS/MuMu Android Device.app/Contents/MacOS/tools/adb"
        adb.parent.mkdir(parents=True)
        adb.touch(mode=0o755)
        assert default_mumu_app((system_apps, user_apps)) == mumu
        assert mumu_adb(mumu) == str(adb)
        generate(folder / "cert")
        assert prepare_server_tls(folder / "cert")[1]["server"]
        root = tk.Tk()
        try:
            root.withdraw()
            (folder / "preview-settings.json").write_text(json.dumps({"project": ""}))
            with patch.object(Preview, "detect"):
                preview = Preview(root, folder)
            root.update()
            assert not preview.profile_ready and preview.tabs.select() == str(preview.setup_page)
            preview.show_targets(["127.0.0.1:16448"], "127.0.0.1:16448")
            preview.select_target()
            assert preview.platform.cget("text") == "MuMuPlayer Pro · 127.0.0.1:16448"
            assert preview.start_button.cget("text") == "Play"
            check_project_session(preview, folder)
            # Exercise each worker via the packaged interpreter and a private empty account.
            for path in (preview.session.state, preview.session.content / "reference"):
                path.mkdir(parents=True)
            for name in ("manifest.json", "content-manifest.json", "reference/static_data_get.bin"):
                (preview.session.content / name).touch()
            (preview.session.content / "import-report.json").write_text(
                json.dumps({"result": "PASS", "content_id": "test"})
            )
            (preview.session.state / "server.sqlite3").touch()
            preview.render()
            assert preview.tabs.select() == str(preview.play_page)
            check_play_button(preview)
            preview.session.spawn(
                "game",
                [
                    "serve",
                    "--data-dir",
                    preview.session.state,
                    "--reference-dir",
                    preview.session.content / "reference",
                    "--cert-dir",
                    folder / "cert",
                    "--api-port",
                    19100,
                    "--auth-port",
                    19500,
                    "--status-port",
                    19657,
                    "--raid-panel-port",
                    19658,
                ],
            )
            try:
                from urllib.request import urlopen

                def healthy():
                    try:
                        with urlopen("http://127.0.0.1:19657/health", timeout=1) as response:
                            return json.load(response)["service"] == "Guardian Tales 3.57.0 local"
                    except OSError:
                        return False

                preview.session.wait_for(healthy, time.monotonic() + 30)
            finally:
                preview.session.stop()
            assert not preview.session.workers
        finally:
            root.destroy()
    print("Relocated ARM64 bundle: Tk window, sprite decoding, TLS, game worker and stop passed.")


if __name__ == "__main__":
    main()
