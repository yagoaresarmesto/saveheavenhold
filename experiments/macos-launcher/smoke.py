# SPDX-License-Identifier: Apache-2.0
"""Run against the extracted .app, outside the checkout, on an arm64 Mac."""

import hashlib
import io
import json
import platform
import plistlib
import socket
import sqlite3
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

    with (
        patch("session.LocalDevice") as local_device,
        patch("session.subprocess.run") as run,
        patch("session.inspect_apks"),
    ):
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
            device.inspect.assert_called_once_with("3.57.0")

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
        from guardian_tales.launcher.session import SessionIssue, check_package_build

        device.inspect.assert_called_once_with("3.57.0", validate_build=check_package_build)
        run.assert_not_called()

        installed_build = "versionCode=431 versionName=3.57.0"

        def inspect(version, *, validate_build=check_package_build):
            validate_build(installed_build, version)

        device.inspect.side_effect = inspect
        args = ("adb", "127.0.0.1:16448", [base, split])
        with TestCase().assertRaisesRegex(ValueError, "confirm the update"):
            install_game(*args, version="3.58.0")
        run.assert_not_called()

        def upgrade(command, **kwargs):
            nonlocal installed_build
            assert command == [
                *device.server,
                "-t",
                "7",
                "install-multiple",
                "-r",
                "--pkg",
                PACKAGE,
                base,
                split,
            ]
            installed_build = "versionCode=433 versionName=3.58.0"
            return subprocess.CompletedProcess(command, 0, stdout="Success\n", stderr="")

        run.side_effect = upgrade
        assert "updated and verified" in install_game(*args, version="3.58.0", allow_update=True)
        for installed_build in (
            "versionCode=433 versionName=3.58.0",
            "versionCode=444 versionName=4.0",
        ):
            run.reset_mock()
            with TestCase().assertRaises(SessionIssue):
                install_game(*args, version="3.57.0", allow_update=True)
            run.assert_not_called()

        installed_build = "versionCode=431 versionName=3.57.0"
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess(
            [], 1, stdout="Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE]", stderr=""
        )
        with TestCase().assertRaisesRegex(ValueError, "signature"):
            install_game(*args, version="3.58.0", allow_update=True)


def check_restart_ports():
    from guardian_tales.launcher.session import require_free_ports

    for host in ("127.0.0.1", "0.0.0.0"):
        with socket.socket() as listener:
            listener.bind((host, 0))
            listener.listen()
            with TestCase().assertRaisesRegex(ValueError, "is in use"):
                require_free_ports([listener.getsockname()[1]])

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
            accepted, _ = listener.accept()
            accepted.close()
            assert client.recv(1) == b""
    require_free_ports([port])


def check_game_progress():
    from preview import connection_progress

    previous = {"api:/lobby-village/enter": 30, "handshakes": 10}
    current = {**previous, "tls_client_hellos": 5, "platform_https_requests": 2}
    assert connection_progress(current, previous) is None
    for key, expected in (
        ("platform:/app-info", "received the local server configuration"),
        ("platform:/kong/sign-up", "guest credentials issued"),
        ("platform:/kong/sign-in", "guest credentials issued"),
        ("handshakes", "handshake received"),
        ("api:/auth/sign-in", "signed in"),
        ("api:/auth/fetch-account", "retrieved the local account"),
        ("api:/lobby-village/enter", "entered the local village"),
    ):
        current[key] = current.get(key, 0) + 1
        assert expected in connection_progress(current, previous)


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
        patch("preview.messagebox.askyesno", return_value=True) as confirm,
        patch("preview.filedialog.askopenfilenames") as choose,
        patch("preview.ready_device") as ready,
        patch("preview.game_installed", return_value=False) as installed,
        patch("preview.install_game") as install,
        patch.object(preview.session, "start_mumu") as start,
        patch.object(
            preview.session, "backend_health", return_value={"counters": {"handshakes": 6}}
        ) as health,
    ):
        device = ready.return_value
        device.serial = "127.0.0.1:16448"
        device.identity.return_value = "device-a"
        component = f"{PACKAGE}/.Game"

        def services(adb, serial, report, *, device):
            assert adb == "adb" and serial == device.serial
            preview.session.initial_counters = {"handshakes": 6}
            preview.session.game_device = device
            preview.session.panel_port = 17658

        start.side_effect = services
        choose.return_value = ()
        preview.start_button.invoke()
        wait_for(lambda: not preview.busy)
        assert "cancelled" in preview.play_status.label.cget("text")
        start.assert_not_called()
        install.assert_not_called()

        choose.return_value = ("game.apks",)
        device.identity.side_effect = ["device-a", "device-b"]
        preview.start_button.invoke()
        wait_for(lambda: not preview.busy)
        assert "instance changed" in preview.play_status.label.cget("text")
        install.assert_not_called()
        start.assert_not_called()

        device.identity.side_effect = None
        install.side_effect = ValueError("Invalid game file")
        preview.start_button.invoke()
        wait_for(lambda: not preview.busy)
        assert "Invalid game file" in preview.play_status.label.cget("text")
        start.assert_not_called()
        install.reset_mock(side_effect=True)

        device.call.side_effect = [(component + "\n").encode(), b"Status: ok\n"]
        preview.start_button.invoke()
        wait_for(lambda: not preview.busy and device.call.call_count == 2)
        install.assert_called_once_with(
            "adb",
            device.serial,
            choose.return_value,
            device=device,
            version="3.57.0",
            allow_update=False,
        )
        assert device.call.call_args.args[-2:] == ("-n", component)
        assert "opened" in preview.play_status.label.cget("text")
        wait_for(lambda: "Waiting" in preview.connection_label.cget("text"))
        health.return_value = {"counters": {"handshakes": 7}}
        wait_for(lambda: preview.connection_label.cget("text") == "Local game handshake received.")
        preview.session.stop()
        preview.render()
        assert not preview.connection_label.winfo_manager()

        # A dump import retains a verified APK set. Play must use those copies
        # without reopening a picker for the now-unneeded original dump.
        choose.reset_mock()
        install.reset_mock()
        start.reset_mock()
        device.call.reset_mock()
        copied_apks = ["retained-base.apk", "retained-arm64.apk"]
        installers = preview.session.content / "installers"
        installers.mkdir()
        try:
            with patch("preview.imported_apks", return_value=copied_apks) as retained:
                device.call.side_effect = [(component + "\n").encode(), b"Status: ok\n"]
                preview.start_button.invoke()
                wait_for(lambda: not preview.busy and device.call.call_count == 2)
                retained.assert_called_once_with(preview.session.content)
                choose.assert_not_called()
                install.assert_called_once_with(
                    "adb",
                    device.serial,
                    copied_apks,
                    device=device,
                    version="3.57.0",
                    allow_update=False,
                )
                assert start.call_count == 1
                preview.session.stop()
                preview.render()
        finally:
            installers.rmdir()

        choose.reset_mock()
        installed.return_value = True
        preview.apk.invoke()
        wait_for(lambda: not preview.busy)
        assert "verified on" in preview.play_status.label.cget("text")
        from guardian_tales.launcher.session import GameUpdateRequired, check_package_build

        device.inspect.assert_called_once_with("3.57.0", validate_build=check_package_build)
        choose.assert_not_called()
        assert start.call_count == 1

        # Prepare the older installation for the imported game files. Both sources
        # require confirmation, even when the dump already supplied verified APKs.
        for retained in (False, True):
            if retained:
                installers.mkdir()
            try:
                with (
                    patch("preview.installed_version", return_value="3.58.0"),
                    patch("preview.imported_apks", return_value=copied_apks),
                    patch(
                        "preview.game_update", return_value=GameUpdateRequired("3.57.0", "3.58.0")
                    ),
                ):
                    for approve in (False, True):
                        install.reset_mock()
                        choose.reset_mock()
                        confirm.reset_mock()
                        confirm.return_value = approve
                        preview.apk.invoke()
                        wait_for(lambda: not preview.busy)
                        assert confirm.call_args.args[0] == "Update Guardian Tales"
                        assert (
                            "3.57.0" in confirm.call_args.args[1]
                            and "3.58.0" in confirm.call_args.args[1]
                        )
                        assert choose.called == (not retained)
                        if approve:
                            install.assert_called_once_with(
                                "adb",
                                device.serial,
                                copied_apks if retained else choose.return_value,
                                device=device,
                                version="3.58.0",
                                allow_update=True,
                            )
                        else:
                            install.assert_not_called()
            finally:
                if retained:
                    installers.rmdir()

        preview.instances = [(4, "Original", "/original", device.serial)]
        with patch(
            "preview.mumu_instances", return_value=[(5, "Replacement", "/new", device.serial)]
        ):
            preview.apk.invoke()
            wait_for(lambda: not preview.busy)
            assert "instance moved" in preview.play_status.label.cget("text")
        preview.instances = []

        device.inspect.side_effect = ValueError("Unsupported game version")
        preview.start_button.invoke()
        wait_for(lambda: not preview.busy)
        assert "Unsupported game version" in preview.play_status.label.cget("text")
        assert start.call_count == 1
        choose.assert_not_called()


def check_instance_list(folder):
    from session import create_instance, mumu_instances, open_instance, ready_device

    app = folder / "test-mumu.app"
    tool = app / "Contents/MacOS/mumutool"
    tool.parent.mkdir(parents=True)
    tool.touch()
    rows = [
        {"index": 4, "name": "New", "bundle_path": "/new", "state": "stopped"},
        {"index": 2, "name": "Original", "bundle_path": "/original", "adb_port": 16448},
    ]

    def reply(payload, status=0):
        return subprocess.CompletedProcess([], status, stdout=json.dumps(payload), stderr="")

    with patch(
        "session.subprocess.run", return_value=reply({"errcode": 0, "return": {"results": rows}})
    ):
        assert mumu_instances(app) == [
            (2, "Original", "/original", "127.0.0.1:16448"),
            (4, "New", "/new", None),
        ]
    with (
        patch("session.mumu_instances") as discover,
        patch("session.subprocess.run", return_value=reply({"errcode": 0})) as run,
    ):
        discover.side_effect = [[(4, "New", "/new", None)], [(4, "New", "/new", "127.0.0.1:27400")]]
        assert open_instance(app, 4, "/new") == "127.0.0.1:27400"
        assert run.call_args.args[0] == [tool, "open", "4"]
        run.reset_mock()
        discover.side_effect = [[(4, "Replacement", "/elsewhere", None)]]
        with TestCase().assertRaisesRegex(ValueError, "changed"):
            open_instance(app, 4, "/new")
        run.assert_not_called()

    with patch("session.subprocess.run") as run:
        run.return_value = reply({"errcode": 0, "return": rows[0]})
        assert create_instance(app) == (4, "/new")
        command = run.call_args.args[0]
        assert command[:-1] == [tool, "create", "--type", "phone", "--setting"]
        assert json.loads(command[-1]) == {"vmRootEnable": True, "systemWritable": False}
        run.return_value = reply({"errcode": 0, "return": {}})
        with TestCase().assertRaisesRegex(ValueError, "select the new instance"):
            create_instance(app)
        run.return_value = reply({"errcode": 1, "message": "Out of disk space"})
        with TestCase().assertRaisesRegex(ValueError, "Out of disk space"):
            create_instance(app)

    with (
        patch("session.subprocess.run", return_value=reply({})) as start,
        patch("session.LocalDevice") as device,
        patch("session.time.sleep"),
    ):
        device.return_value.call.side_effect = [RuntimeError("offline"), b"0", b"1"]
        assert ready_device("adb", "127.0.0.1:16448") is device.return_value
        start.assert_called_once_with(
            ["adb", "-L", "tcp:5037", "start-server"], capture_output=True, text=True, timeout=15
        )
        assert device.call_count == 3

    with patch("session.subprocess.run") as start, patch("session.LocalDevice") as connect:
        start.return_value = subprocess.CompletedProcess([], 1, "", "Address already in use")
        with TestCase().assertRaisesRegex(ValueError, "5037.*Address already in use"):
            ready_device("adb", "127.0.0.1:16448")
        start.side_effect = subprocess.TimeoutExpired("start-server", 15)
        with TestCase().assertRaisesRegex(ValueError, "5037.*15 seconds"):
            ready_device("adb", "127.0.0.1:16448")
        connect.assert_not_called()

    stale, current = "127.0.0.1:26720", "127.0.0.1:26721"

    def instances(port):
        return [(3, "Launcher", "/selected", port), (4, "Other", "/other", stale)]

    with (
        patch("session.subprocess.run", return_value=reply({})),
        patch(
            "session.mumu_instances",
            side_effect=[
                subprocess.TimeoutExpired("info", 10),
                instances(stale),
                instances(current),
                instances(current),
                instances(current),
            ],
        ),
        patch("session.LocalDevice") as connect,
        patch("session.time.sleep"),
    ):
        connect.return_value.call.return_value = b"1"
        assert ready_device("adb", stale, app=app, bundle="/selected") is connect.return_value
        assert [c.args[1] for c in connect.call_args_list] == [stale, current]

    with (
        patch("session.subprocess.run", return_value=reply({})),
        patch("session.mumu_instances", return_value=instances(current)),
        patch("session.LocalDevice") as connect,
    ):
        with TestCase().assertRaisesRegex(ValueError, "removed"):
            ready_device("adb", stale, app=app, bundle="/deleted")
        connect.assert_not_called()


def check_mac_session_worker(folder):
    from session import MacSession

    session = MacSession(folder / "play-worker")
    session.prepare_cert()
    ca = session.cert / "ca.pem"
    first_ca = ca.read_bytes()
    session.state.mkdir(parents=True)
    (session.state / "server.sqlite3").touch()
    session.logs.mkdir()
    (session.logs / "bridge.log").write_text("MAC PLAY SESSION READY: synthetic bridge\n")
    adb, serial = "adb", "127.0.0.1:16448"
    health = {"imported_account": True, "counters": {"handshakes": 5}}

    with (
        patch("session.content_status", return_value=True),
        patch("session.require_free_ports"),
        patch("session.active_services", return_value=[(10100,), (18081,)]),
        patch("session.LocalDevice") as connect,
        patch(
            "guardian_tales.runtime.client_cert.time.time", return_value=time.time() + 31 * 86400
        ),
        patch.object(session, "backend_health", return_value=health),
        patch.object(session, "spawn") as spawn,
        patch.object(session, "wait_for") as wait_for,
    ):
        session.start_mumu(adb, serial, lambda _: None)
        assert ca.read_bytes() != first_ca
        assert (session.cert / "localhost-cert.pem").read_bytes().endswith(ca.read_bytes())
        backend_args = spawn.call_args_list[0].args[1]
        assert backend_args[backend_args.index("--cert-dir") + 1] == session.cert
        assert spawn.call_args.args[0] == "bridge"
        arguments = spawn.call_args.args[1]
        assert (
            arguments[arguments.index("--expected-identity") + 1]
            == connect.return_value.identity.return_value
        )
        assert arguments[:3] == ["android-bridge", "mac", "play"]
        assert arguments[arguments.index("--cert-dir") + 1] == session.cert
        assert session.initial_counters == health["counters"]
        assert wait_for.call_count == 3
        assert all(call.args[0]() for call in wait_for.call_args_list)


def check_bundle_update(app, archive):
    import mac_updates
    from preview import Preview

    from guardian_tales.launcher import updates
    from guardian_tales.launcher.ui import UpdatePreview

    info = mac_updates.bundle_info(app)
    version, build = info["CFBundleShortVersionString"], info["GTReleaseBuild"]
    name = f"Guardian-Tales-Local-Launcher-{version}-macOS-arm64.zip"
    url = f"https://github.com/yagoaresarmesto/saveheavenhold/releases/download/launcher-mac-{build}/{name}"
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    item = {
        "tag_name": f"launcher-mac-{build}",
        "name": f"macOS launcher {version} (build {build})",
        "body": "## What's new\n\n- Improved practice mode\n\n## Installation\n\nDownload the ZIP.",
        "draft": False,
        "prerelease": False,
        "html_url": url.replace("/download/", "/tag/").removesuffix("/" + name),
        "assets": [
            {
                "name": name,
                "browser_download_url": url,
                "size": archive.stat().st_size,
                "state": "uploaded",
                "digest": "sha256:" + digest,
            }
        ],
    }

    def github(request, **kwargs):
        if request == url:
            return archive.open("rb")
        return io.BytesIO(json.dumps([{"tag_name": "launcher-win-99"}, item]).encode())

    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        installed = directory / mac_updates.APP_NAME
        contents = installed / "Contents"
        contents.mkdir(parents=True)
        old = {**info, "GTReleaseBuild": 3}
        (contents / "Info.plist").write_bytes(plistlib.dumps(old))
        profile = directory / "Application Support/SaveHeavenhold Mac Preview"
        state = profile / "local/state"
        state.mkdir(parents=True)
        save = state / "server.sqlite3"
        db = sqlite3.connect(save)
        with db:
            db.execute("CREATE TABLE progress (level INTEGER)")
            db.execute("INSERT INTO progress VALUES (77)")
        db.close()
        settings = profile / "preview-settings.json"
        settings.write_text('{"target":"127.0.0.1:26624"}')
        kr = profile / "regions/KR"
        kr_save = kr / "local/state/server.sqlite3"
        kr_save.parent.mkdir(parents=True)
        with sqlite3.connect(kr_save) as kr_db:
            kr_db.execute("CREATE TABLE progress (level INTEGER)")
            kr_db.execute("INSERT INTO progress VALUES (19)")
        kr_db.close()
        kr_settings = kr / "preview-settings.json"
        kr_settings.write_text('{"target":"127.0.0.1:26625"}')
        marker = profile / "launcher-region.json"
        marker.write_text('{"base":"Global","active":"KR"}')
        before = {p: p.read_bytes() for p in (save, settings, kr_save, kr_settings, marker)}
        release = updates.Release(build, url, archive.stat().st_size, digest, version)
        assert not mac_updates.is_newer(installed, updates.Release(3, "", 1, "", version))
        assert mac_updates.is_newer(installed, release)
        with patch.object(updates, "urlopen", side_effect=github):
            bad_release = updates.Release(build, url, release.size, "0" * 64, version)
            with TestCase().assertRaisesRegex(ValueError, "SHA-256"):
                mac_updates.install(installed, bad_release, lambda _: None)
            assert mac_updates.bundle_info(installed) == old
            assert all(p.read_bytes() == data for p, data in before.items())
            root = tk.Tk()
            root.withdraw()
            try:
                with (
                    patch.object(Preview, "detect"),
                    patch.object(Preview, "update_package", return_value=installed),
                ):
                    preview = Preview(root, profile)
                assert preview.region == "KR" and preview.session.profile == kr
                button = next(b for b in preview.actions if b.cget("text") == "Check for updates")
                button.invoke()
                deadline = time.monotonic() + 90
                confirmed = False
                while not preview.restart and time.monotonic() < deadline:
                    root.update()
                    if not preview.busy and not preview.restart:
                        dialog = next(
                            (w for w in root.winfo_children() if isinstance(w, UpdatePreview)), None
                        )
                        assert dialog and not confirmed, preview.update_status.label.cget("text")
                        assert dialog.notes.get("1.0", "end-1c") == "• Improved practice mode"
                        confirmed = True
                        dialog.confirm.invoke()
                    time.sleep(0.02)
                assert confirmed and preview.restart
            finally:
                if not preview.restart:
                    root.destroy()
        assert mac_updates.bundle_info(installed) == info
        assert not mac_updates.is_newer(installed, release)
        assert all(p.read_bytes() == data for p, data in before.items())
        assert not list(directory.glob(".gt-launcher-update-*"))
    print(
        "Check for updates installed a verified same-version build and preserved both regional saves and settings."
    )


def check_packaged_backend(session, folder, version):
    session.spawn(
        "game",
        [
            "serve",
            "--data-dir",
            session.state,
            "--reference-dir",
            session.content / "reference",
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
                    return json.load(response)["service"] == f"Guardian Tales {version} local"
            except OSError:
                return False

        session.wait_for(healthy, time.monotonic() + 30)
    finally:
        session.stop()
    assert not session.workers


def main():
    app = Path(sys.argv[1]).resolve()
    resources = app / "Contents/Resources"
    with (app / "Contents/Info.plist").open("rb") as stream:
        version = plistlib.load(stream)["CFBundleShortVersionString"]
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

    if len(sys.argv) > 2:
        check_bundle_update(app, Path(sys.argv[2]).resolve())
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
        check_restart_ports()
        check_game_progress()
        check_apks_install(folder)
        check_instance_list(folder)
        check_mac_session_worker(folder)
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
            (folder / "preview-settings.json").write_text(
                json.dumps({"project": str(folder / "absent-checkout")})
            )
            with patch.object(Preview, "detect"):
                preview = Preview(root, folder)
            root.update()
            assert root.title() == "Guardian Tales - Local Launcher"
            assert preview.package == app
            assert preview.updater.installed_label(app).startswith(f"macOS {version} ")
            assert any(button.cget("text") == "Check for updates" for button in preview.actions)
            assert preview.settings_path.name == "preview-settings.json"
            assert not preview.profile_ready and preview.tabs.select() == str(preview.setup_page)
            preview.show_targets(["127.0.0.1:16448"], "127.0.0.1:16448")
            preview.select_target()
            assert preview.platform.cget("text") == "MuMuPlayer Pro · 127.0.0.1:16448"
            assert preview.start_button.cget("text") == "Play"
            assert "project" not in preview.settings
            # Exercise each worker via the packaged interpreter and a private empty account.
            for path in (preview.session.state, preview.session.content / "reference"):
                path.mkdir(parents=True)
            for name in ("manifest.json", "reference/static_data_get.bin"):
                (preview.session.content / name).touch()
            (preview.session.content / "content-manifest.json").write_text(
                json.dumps({"client": {"version": "3.57.0", "version_code": 431}})
            )
            (preview.session.content / "import-report.json").write_text(
                json.dumps({"result": "PASS", "content_id": "test"})
            )
            (preview.session.state / "server.sqlite3").touch()
            preview.render()
            assert preview.tabs.select() == str(preview.play_page)
            preview.instances = [(4, "New", "/new", None)]
            preview.show_targets([], "/new")
            preview.select_target()
            assert (
                preview.selector.cget("text") == "New" and preview.settings["mumu_bundle"] == "/new"
            )
            with patch.object(preview, "boot_instance") as boot:
                preview.start_button.invoke()
                boot.assert_called_once_with(4, "/new", then=preview.start)
            preview.instances = []
            preview.show_targets(["127.0.0.1:16448"], "127.0.0.1:16448")
            preview.select_target()
            check_play_button(preview)
            for version, code in (("3.57.0", 431), ("3.58.0", 433)):
                (preview.session.content / "content-manifest.json").write_text(
                    json.dumps({"client": {"version": version, "version_code": code}})
                )
                check_packaged_backend(preview.session, folder, version)
        finally:
            root.destroy()
    print("Relocated ARM64 bundle: Tk window, sprite decoding, TLS, game worker and stop passed.")


if __name__ == "__main__":
    main()
