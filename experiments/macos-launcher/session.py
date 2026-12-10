# SPDX-License-Identifier: Apache-2.0
"""Apple Silicon preview. Use MuMu's local ADB and the existing Mac bridge."""

import argparse
import json
import os
import subprocess
import time
from http.client import HTTPConnection
from pathlib import Path

from guardian_tales.content.dump_import import inspect_apks
from guardian_tales.content.versions import DEFAULT_VERSION, GLOBAL_BUILDS, installed_version
from guardian_tales.launcher.session import (
    GameUpdateRequired,
    Session,
    apk_files,
    apk_install_error,
    check_package_build,
    open_game_activity,
    require_free_ports,
    startup_step,
)
from guardian_tales.launcher.setup import content_status
from guardian_tales.runtime.android_bridge import PACKAGE
from guardian_tales.runtime.mac_bridge import LocalDevice, local_serial, restore_mac_session
from guardian_tales.runtime.service_control import active_services
from guardian_tales.runtime.state_lock import StateLock


def mumu_adb(app):
    base = Path(app) / "Contents/MacOS"
    for relative in (
        "MuMuEmulator.app/Contents/MacOS/tools/adb",
        "MuMuPlayerPro.app/Contents/MacOS/tools/adb",
        "MuMu Android Device.app/Contents/MacOS/tools/adb",
        "tools/adb",
        "adb",
    ):
        candidate = base / relative
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise ValueError("Choose the installed MuMuPlayer application containing its ADB tool.")


def default_mumu_app(folders):
    for folder in folders:
        for name in ("MuMuPlayer.app", "MuMuPlayer Pro.app"):
            app = folder / name
            try:
                mumu_adb(app)
            except ValueError:
                continue
            return app
    return folders[0] / "MuMuPlayer.app"


def endpoints(adb):
    output = subprocess.check_output(
        [adb, "-H", "127.0.0.1", "-P", "5037", "devices"], timeout=15, text=True
    )
    result = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1] == "device":
            try:
                result.append(local_serial(fields[0]))
            except argparse.ArgumentTypeError:
                continue
    return result


def endpoint(value):
    value = value.strip()
    if value.isascii() and value.isdecimal():
        value = "127.0.0.1:" + value
    return local_serial(value)


def mumu_command(tool, *args, timeout):
    reply = subprocess.run([tool, *args], capture_output=True, text=True, timeout=timeout)
    try:
        result = json.loads(reply.stdout)
    except ValueError:
        detail = (reply.stderr.strip() or reply.stdout.strip()).splitlines()
        raise ValueError(f"MuMu {args[0]}: {detail[0] if detail else 'no response'}") from None
    if reply.returncode or result.get("errcode") != 0:
        raise ValueError(f"MuMu {args[0]}: {result.get('message') or 'operation failed'}")
    return result.get("return")


def mumu_instances(app):
    tool = Path(app) / "Contents/MacOS/mumutool"
    if not tool.is_file():
        return []
    result = mumu_command(tool, "info", "all", timeout=10)
    rows = []
    for row in result["results"]:
        if type(row.get("index")) is not int or not row.get("name") or not row.get("bundle_path"):
            continue
        port = row.get("adb_port")
        serial = f"127.0.0.1:{port}" if type(port) is int and 1024 <= port <= 65535 else None
        rows.append((row["index"], row["name"], row["bundle_path"], serial))
    return sorted(rows)


def create_instance(app):
    tool = Path(app) / "Contents/MacOS/mumutool"
    settings = json.dumps({"vmRootEnable": True, "systemWritable": False})
    row = mumu_command(tool, "create", "--type", "phone", "--setting", settings, timeout=180)
    if not isinstance(row, dict) or type(row.get("index")) is not int or not row.get("bundle_path"):
        raise ValueError("Refresh MuMu and select the new instance by name.")
    return row["index"], row["bundle_path"]


def open_instance(app, index, bundle):
    tool = Path(app) / "Contents/MacOS/mumutool"

    def locate():
        for item in mumu_instances(app):
            if item[0] == index and item[2] == bundle:
                return item
        raise ValueError("This MuMu instance changed. Refresh the instance list.")

    row = locate()
    if row[3]:
        return row[3]
    mumu_command(tool, "open", str(index), timeout=30)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        row = locate()
        if row[3]:
            return row[3]
        time.sleep(1)
    raise ValueError("MuMu has not reported an ADB address. Wait for Android and refresh MuMu.")


def ready_device(adb, serial, *, app=None, bundle=None, start_stopped=False):
    def selected_instance():
        rows = [row for row in mumu_instances(app) if row[2] == bundle]
        if len(rows) != 1:
            raise ValueError("The selected MuMu instance moved or was removed. Refresh MuMu.")
        return rows[0]

    # MuMu's ADB treats an explicit -H 127.0.0.1 as a remote server and cannot
    # start it. The hostless listen socket starts or reuses the local daemon.
    try:
        reply = subprocess.run(
            [adb, "-L", "tcp:5037", "start-server"], capture_output=True, text=True, timeout=15
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError(
            "The local ADB server did not respond on port 5037 within 15 seconds."
        ) from error
    if reply.returncode:
        detail = reply.stderr.strip() or reply.stdout.strip()
        raise ValueError(f"Could not start the local ADB server on port 5037. {detail}".strip())

    deadline = time.monotonic() + 90
    last_error = "Android is still starting."
    while time.monotonic() < deadline:
        if bundle:
            try:
                index, _, _, serial = selected_instance()
            except subprocess.TimeoutExpired as error:
                last_error = str(error)
                time.sleep(1)
                continue
            if not serial and start_stopped:
                serial = open_instance(app, index, bundle)
                start_stopped = False
        try:
            if serial:
                device = LocalDevice(adb, serial)
                booted = device.call("shell", "getprop", "sys.boot_completed").strip() == b"1"
                if booted and (not bundle or selected_instance()[3] == serial):
                    return device
        except (ValueError, RuntimeError, subprocess.SubprocessError) as error:
            last_error = str(error)
        time.sleep(1)
    raise ValueError(f"Android at {serial} is unavailable. {last_error}")


def game_installed(device):
    installed = device.call("shell", "pm", "list", "packages", "--user", "current", PACKAGE)
    return f"package:{PACKAGE}".encode() in installed.splitlines()


def game_update(device, version):
    """Return the upgrade offered for this installed Global build, if any."""
    try:
        device.inspect(version, validate_build=check_package_build)
    except GameUpdateRequired as update:
        return update
    return None


def install_game(
    adb, serial, selection, *, device=None, version=DEFAULT_VERSION, allow_update=False
):
    device = device or LocalDevice(adb, serial)
    flags = []
    if game_installed(device):
        update = game_update(device, version)
        if not update:
            return f"Guardian Tales {version} ({GLOBAL_BUILDS[version]}) is already installed."
        if not allow_update:
            raise ValueError(f"{update} Retry to confirm the update.")
        flags.append("-r")
    if isinstance(selection, (str, os.PathLike)):
        selection = [selection]
    with apk_files(selection) as packages:
        inspect_apks(packages, expected_version=version)
        action = "install-multiple" if len(packages) > 1 else "install"
        try:
            reply = subprocess.run(
                [
                    *device.server,
                    "-t",
                    device.transport,
                    action,
                    *flags,
                    "--pkg",
                    PACKAGE,
                    *packages,
                ],
                capture_output=True,
                text=True,
                timeout=180,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError(
                "Android is taking longer than expected. Wait a moment, then try Play again."
            ) from error
        if reply.returncode or "Success" not in reply.stdout.splitlines():
            raise apk_install_error(reply.stdout + "\n" + reply.stderr)
    device.inspect(version)
    action = "updated" if flags else "installed"
    return f"Guardian Tales {version} ({GLOBAL_BUILDS[version]}) {action} and verified."


class MacSession(Session):
    """Run the host services and the temporary MuMu stock-client bridge."""

    def start_mumu(self, adb, serial, status, *, device=None):
        if self.workers:
            raise ValueError("Stop the current session first.")
        if self.bridge_record().get("active"):
            raise ValueError("Restore the previous connection on the original instance first.")
        if not content_status(self.content) or not (self.state / "server.sqlite3").is_file():
            raise ValueError("Import the content pack and account in Setup first.")
        self.client_version = installed_version(self.content)
        device = device or LocalDevice(adb, serial)
        device.inspect(self.client_version)
        expected_identity = device.identity()
        require_free_ports((10100, 10500, 17657, 17658, 18081))
        status("Preparing local certificates…")
        with startup_step("Could not prepare the local certificates.", "Open data folder"):
            self.prepare_cert()
        refs = self.content / "reference"
        try:
            status("Starting the game backend and content server…")
            self.spawn(
                "game",
                [
                    "serve",
                    "--data-dir",
                    self.state,
                    "--reference-dir",
                    refs,
                    "--cert-dir",
                    self.cert,
                    "--raid-panel-port",
                    17658,
                ],
            )
            self.spawn(
                "cdn",
                [
                    "assets",
                    "--reference-dir",
                    refs,
                    "--resource-root",
                    self.content / "resources/files",
                    "--port",
                    18081,
                    "--journal",
                    self.local / "cdn-requests.jsonl",
                ],
            )
            deadline = time.monotonic() + 120
            self.wait_for(
                lambda: any(
                    port == 10100
                    for port, *_ in active_services("game", self.state / "server.sqlite3")
                ),
                deadline,
            )
            self.wait_for(
                lambda: any(port == 18081 for port, *_ in active_services("cdn", self.content)),
                deadline,
            )
            health = self.backend_health()
            if health.get("imported_account") is not True:
                raise ValueError(
                    "The local backend did not load the imported account. Check Setup."
                )
            status("Applying temporary local routing and certificate trust in MuMu…")
            log = self.logs / "bridge.log"
            with startup_step("The local game bridge did not become ready.", log=log):
                self.spawn(
                    "bridge",
                    [
                        "android-bridge",
                        "mac",
                        "play",
                        "--adb",
                        adb,
                        "--serial",
                        serial,
                        "--expected-identity",
                        expected_identity,
                        "--client-version",
                        self.client_version,
                        "--cert-dir",
                        self.cert,
                        "--session-dir",
                        self.bridge,
                        "--cdn-port",
                        18081,
                    ],
                )
                self.wait_for(
                    lambda: "MAC PLAY SESSION READY:" in log.read_text(errors="replace"),
                    time.monotonic() + 180,
                )
            self.panel_port = 17658
            self.initial_counters = health["counters"]
            self.game_device = device
        except BaseException:
            self.stop()
            raise

    def backend_health(self):
        connection = HTTPConnection("127.0.0.1", 17657, timeout=2)
        try:
            connection.request("GET", "/health")
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"Local game status returned HTTP {response.status}.")
            health = json.load(response)
            if health.get("service") != f"Guardian Tales {self.client_version} local":
                raise ValueError("The local status port belongs to another service.")
            return health
        finally:
            connection.close()

    def open_game(self):
        if not self.game_device:
            raise ValueError("Start a local MuMu session first.")
        self.ensure_alive()
        open_game_activity(self.game_device.serial, self.game_device.call)

    def bridge_record(self):
        if (self.bridge / "mac-forward.json").is_file():
            return {"active": True}
        return super().bridge_record()

    def restore_device(self, device):
        with StateLock(self.bridge):
            restore_mac_session(self.bridge, device, self.cert, 18081)
        return "The selected instance’s local connection has been restored."
