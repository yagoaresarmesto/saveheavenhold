# SPDX-License-Identifier: Apache-2.0
"""Apple Silicon preview. Use MuMu's local ADB and the existing Mac bridge."""

import argparse
import json
import os
import subprocess
import time
from http.client import HTTPConnection
from pathlib import Path

from guardian_tales.launcher.session import (
    Session,
    apk_files,
    open_game_activity,
    require_free_ports,
)
from guardian_tales.launcher.setup import content_status
from guardian_tales.runtime.android_bridge import PACKAGE
from guardian_tales.runtime.mac_bridge import LocalDevice, local_serial
from guardian_tales.runtime.service_control import active_services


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
    row = mumu_command(tool, "create", "--type", "phone", timeout=180)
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


def ready_device(adb, serial):
    deadline = time.monotonic() + 90
    last_error = "Android is still starting."
    while time.monotonic() < deadline:
        try:
            device = LocalDevice(adb, serial)
            if device.call("shell", "getprop", "sys.boot_completed").strip() == b"1":
                return device
        except (ValueError, RuntimeError, subprocess.SubprocessError) as error:
            last_error = str(error)
        time.sleep(1)
    raise ValueError(f"Android at {serial} is unavailable. {last_error}")


def game_installed(device):
    installed = device.call("shell", "pm", "list", "packages", "--user", "current", PACKAGE)
    return f"package:{PACKAGE}".encode() in installed.splitlines()


def install_game(adb, serial, selection, *, device=None):
    device = device or LocalDevice(adb, serial)
    if game_installed(device):
        device.inspect()
        return "Guardian Tales 3.57.0 (431) is already installed."
    if isinstance(selection, (str, os.PathLike)):
        selection = [selection]
    with apk_files(selection) as packages:
        action = "install-multiple" if len(packages) > 1 else "install"
        reply = subprocess.run(
            [*device.server, "-t", device.transport, action, "--pkg", PACKAGE, *packages],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if reply.returncode or "Success" not in reply.stdout:
            raise ValueError((reply.stderr or reply.stdout).strip() or "ADB installation failed.")
    device.inspect()
    return "Guardian Tales 3.57.0 (431) installed and verified."


class MacSession(Session):
    """Reuse the host services, worker lifecycle and Mac-only forwarding contract."""

    def start_mumu(self, adb, serial, status, *, device=None):
        if self.workers:
            raise ValueError("Stop the current session first.")
        if self.recovery.exists():
            raise ValueError("Restore the previous connection on the original instance first.")
        if not content_status(self.content) or not (self.state / "server.sqlite3").is_file():
            raise ValueError("Import the content pack and account in Setup first.")
        device = device or LocalDevice(adb, serial)
        device.inspect()
        require_free_ports((10100, 10500, 17657, 17658, 18081))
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
            status("Checking the local backend from Android…")
            self.spawn(
                "bridge",
                [
                    "android-bridge",
                    "mac",
                    "run",
                    "--adb",
                    adb,
                    "--serial",
                    serial,
                    "--cert-dir",
                    self.cert,
                    "--session-dir",
                    self.bridge,
                    "--cdn-port",
                    18081,
                ],
            )
            self.wait_for(
                lambda: "LOCAL PORTS READY:"
                in (self.logs / "bridge.log").read_text(errors="replace"),
                deadline,
            )
            self.panel_port = 17658
            self.initial_handshakes = self.handshake_count()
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
            if health.get("service") != "Guardian Tales 3.57.0 local":
                raise ValueError("The local status port belongs to another service.")
            return health
        finally:
            connection.close()

    def handshake_count(self):
        return int(self.backend_health()["counters"].get("handshakes", 0))

    def open_game(self):
        if not self.game_device:
            raise ValueError("Start a local MuMu session first.")
        self.ensure_alive()
        open_game_activity(self.game_device.serial, self.game_device.call)

    def bridge_record(self):
        return {"active": self.recovery.is_file()}

    @property
    def recovery(self):
        return self.bridge / "mac-forward.json"

    def restore_device(self, adb, serial):
        from guardian_tales.runtime.mac_bridge import ForwardSession
        from guardian_tales.runtime.state_lock import StateLock

        with StateLock(self.bridge):
            ForwardSession(self.bridge, LocalDevice(adb, serial)).restore()
        return "The selected instance’s local connection has been restored."
