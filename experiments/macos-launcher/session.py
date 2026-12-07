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


def install_game(adb, serial, selection):
    device = LocalDevice(adb, serial)
    installed = device.call("shell", "pm", "list", "packages", "--user", "current", PACKAGE)
    if f"package:{PACKAGE}".encode() in installed.splitlines():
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

    def start_mumu(self, adb, serial, status):
        if self.workers:
            raise ValueError("Stop the current session first.")
        if self.recovery.exists():
            raise ValueError("Restore the previous connection on the original instance first.")
        if not content_status(self.content) or not (self.state / "server.sqlite3").is_file():
            raise ValueError("Import the content pack and account in Setup first.")
        device = LocalDevice(adb, serial)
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

    def handshake_count(self):
        connection = HTTPConnection("127.0.0.1", 17657, timeout=2)
        try:
            connection.request("GET", "/health")
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"Local game status returned HTTP {response.status}.")
            health = json.load(response)
            if health.get("service") != "Guardian Tales 3.57.0 local":
                raise ValueError("The local status port belongs to another service.")
            return int(health["counters"].get("handshakes", 0))
        finally:
            connection.close()

    def open_game(self):
        if not self.game_device or not self.panel_port:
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
