# SPDX-License-Identifier: Apache-2.0
"""Apple Silicon launcher using the shared Play and Setup views."""

import argparse
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from http.client import HTTPException
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import mac_updates
from session import (
    MacSession,
    create_instance,
    default_mumu_app,
    endpoint,
    endpoints,
    game_installed,
    game_update,
    install_game,
    mumu_adb,
    mumu_instances,
    open_instance,
    ready_device,
)

from guardian_tales.content.versions import GLOBAL_BUILDS, installed_version
from guardian_tales.launcher.appearance import MUTED
from guardian_tales.launcher.session import SessionIssue, imported_apks
from guardian_tales.launcher.ui import HOST, Launcher
from guardian_tales.runtime.mac_play_bridge import MacMuMuDevice
from guardian_tales.runtime.state_lock import StateLock

WAITING_FOR_GAME = "Local routing and trust verified · Waiting for the game…"


def connection_progress(counters, baseline):
    # A save import can include successful logins and village entries from another machine.
    for message, keys in (
        ("The game entered the local village.", ("api:/lobby-village/enter",)),
        ("The game retrieved the local account.", ("api:/auth/fetch-account",)),
        ("The game signed in to the local backend.", ("api:/auth/sign-in",)),
        ("Local game handshake received.", ("handshakes",)),
        ("Local guest credentials issued.", ("platform:/kong/sign-in", "platform:/kong/sign-up")),
        ("The game received the local server configuration.", ("platform:/app-info",)),
    ):
        if any(counters.get(key, 0) > baseline.get(key, 0) for key in keys):
            return message
    return None


class Preview(Launcher):
    session_class = MacSession
    settings_name = "preview-settings.json"
    window_title = "Guardian Tales - Local Launcher"
    version_label = "macOS launcher · Apple Silicon"
    update_platform = "macOS"
    updater = mac_updates

    def update_package(self):
        resources = Path(__file__).resolve().parent
        app = resources.parent.parent
        if resources.name == "Resources" and (app / mac_updates.EXECUTABLE).is_file():
            return app
        return None

    def __init__(self, root, profile):
        self.observed_device = None
        self.observations = queue.SimpleQueue()
        self.instances = []
        self.stopped_targets = {}
        super().__init__(root, profile)

    def initial_cli(self):
        self.settings.pop("project", None)
        app = Path(self.settings.get("app") or "/Applications/MuMuPlayer Pro.app")
        if not app.is_dir():
            app = default_mumu_app((Path("/Applications"), Path.home() / "Applications"))
        self.app = app
        try:
            return Path(mumu_adb(app))
        except ValueError:
            return app / "Contents/MacOS/adb"

    def platform_description(self, target):
        if target[0] in self.stopped_targets:
            return "MuMuPlayer Pro · Play or Prepare instance will start Android"
        return f"MuMuPlayer Pro · {target[0]}"

    def open_folder(self):
        subprocess.Popen(["open", self.session.profile])

    def open_log(self, path):
        subprocess.Popen(["open", "-t", path])

    def pick_cli(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose MuMuPlayer Pro",
            initialdir="/Applications",
            filetypes=[("Mac applications", "*.app")],
        )
        if path:
            try:
                mumu_adb(path)
            except ValueError as error:
                self.mumu_status.set(str(error), warning=True)
                return
            self.settings["app"] = path
            self.remember()
            self.detect()

    def build_play(self):
        super().build_play()
        self.apk.configure(text="Prepare instance")
        self.check_button = self.button(
            self.apk.master, "Check instance", self.check, icon="device"
        )
        self.connection_label = self.text(self.play_page, "", 10, MUTED)
        self.connection_label.configure(justify="left", wraplength=680)

    def render(self):
        super().render()
        if (
            self.selection()
            and self.target.get() not in self.stopped_targets
            and not self.session.workers
        ):
            self.check_button["state"] = "disabled" if self.busy else "normal"
            self.check_button.pack(side="left", padx=(6, 0))
        else:
            self.check_button.pack_forget()
        if not self.session.game_device:
            self.connection_label.pack_forget()

    def show_targets(self, rows, preferred):
        self.stopped_targets = {
            bundle: index for index, _, bundle, serial in self.instances if not serial
        }
        labels = {serial: name for _, name, _, serial in self.instances if serial}
        rows = list(dict.fromkeys([*rows, *labels]))
        self.choices = {HOST: None}
        self.offline.clear()
        if preferred != HOST and preferred not in rows and preferred not in self.stopped_targets:
            rows = [*rows, preferred]
            self.offline.add(preferred)
        self.target_menu.delete(0, "end")
        for key in [HOST, *rows]:
            if key != HOST:
                self.choices[key] = (key, labels.get(key, "MuMuPlayer Pro"))
            self.target_menu.add_radiobutton(
                label=f"{labels[key]} · {key}" if key in labels else key,
                value=key,
                variable=self.target,
                command=self.select_target,
            )
        for index, name, bundle, serial in self.instances:
            if not serial:
                self.choices[bundle] = (bundle, name)
                self.target_menu.add_radiobutton(
                    label=f"{name} · Stopped",
                    value=bundle,
                    variable=self.target,
                    command=self.select_target,
                )
        self.target_menu.add_separator()
        self.target_menu.add_command(label="Enter ADB port…", command=self.enter_port)
        if (self.app / "Contents/MacOS/mumutool").is_file():
            self.target_menu.add_command(label="Create new instance…", command=self.create_instance)
        self.target.set(preferred)

    def create_instance(self):
        if not messagebox.askokcancel(
            "Create MuMu instance",
            "Create a dedicated MuMu instance with Root Access and a read-only system disk?",
            parent=self.root,
        ):
            return
        self.boot_instance(then=self.apks)

    def boot_instance(self, index=None, bundle=None, *, then=None):
        def boot():
            target_index, target_bundle = index, bundle
            if target_index is None:
                target_index, target_bundle = create_instance(self.app)
                self.report("Starting the new Android instance…")
            serial = open_instance(self.app, target_index, target_bundle)
            self.report("Waiting for Android to finish starting…")
            device = ready_device(mumu_adb(self.app), serial, app=self.app, bundle=target_bundle)
            return device.serial, self.verified_rows(target_bundle, device)

        def opened(result):
            serial, self.instances = result
            self.show_targets([serial], serial)
            self.select_target()
            if then:
                then()

        self.task(
            "Creating a MuMu instance…" if index is None else "Opening the selected MuMu instance…",
            boot,
            opened,
        )

    def detect(self, notice=None):
        self.cli = self.initial_cli()
        preferred = self.settings.get("target", self.settings.get("serial")) or HOST
        if preferred != HOST:
            try:
                preferred = endpoint(preferred)
            except argparse.ArgumentTypeError:
                preferred = HOST
        self.show_targets([], preferred)
        self.render()
        if not self.cli.is_file():
            return

        def discover():
            try:
                native = mumu_instances(self.app)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                native = []
            try:
                connected = endpoints(self.cli)
            except (OSError, subprocess.SubprocessError):
                if not native:
                    raise
                connected = []
            return connected, native

        def found(result):
            rows, self.instances = result
            rows = list(
                dict.fromkeys([*rows, *(serial for _, _, _, serial in self.instances if serial)])
            )
            select = preferred
            saved_bundle = self.settings.get("mumu_bundle")
            if saved_bundle:
                select = next(
                    (
                        serial or bundle
                        for _, _, bundle, serial in self.instances
                        if bundle == saved_bundle
                    ),
                    HOST,
                )
            elif len(rows) == 1 and preferred == HOST and "target" not in self.settings:
                select = rows[0]
            self.show_targets(rows, select)
            if any(select == (serial or bundle) for _, _, bundle, serial in self.instances):
                self.select_target()

        notice = (
            self.mumu_status if self.tabs.select() == str(self.setup_page) else self.play_status
        )
        self.task("Finding MuMu instances…", discover, found, notice=notice)

    def enter_port(self):
        value = simpledialog.askstring(
            "MuMuPlayer Pro",
            "ADB port from Developer → Open ADB",
            parent=self.root,
            initialvalue=self.settings.get("serial", ""),
        )
        if not value:
            return
        try:
            serial = endpoint(value)
        except argparse.ArgumentTypeError as error:
            self.play_status.set(str(error), warning=True)
            return
        rows = [
            key
            for key in self.choices
            if key != HOST and key not in self.offline and key not in self.stopped_targets
        ]
        self.show_targets(rows, serial)
        self.select_target()

    def select_target(self, event=None):
        self.settings.pop("mumu_bundle", None)
        if self.selection():
            key = self.selection()[0]
            if key not in self.stopped_targets:
                self.settings["serial"] = key
            for _, _, bundle, serial in self.instances:
                if key == (serial or bundle):
                    self.settings["mumu_bundle"] = bundle
                    break
        super().select_target(event)

    def update_endpoint(self, bundle, device, rows):
        if bundle:
            native_keys = {serial or path for _, _, path, serial in self.instances}
            manual = [
                key
                for key in self.choices
                if key != HOST and key not in native_keys and key not in self.offline
            ]
            self.instances = rows
            self.show_targets(manual, device.serial)
            self.select_target()

    def check(self):
        serial, _ = self.selection()
        bundle = self.settings.get("mumu_bundle")

        def verify():
            version = installed_version(self.session.content)
            device = ready_device(mumu_adb(self.app), serial, app=self.app, bundle=bundle)
            MacMuMuDevice(device).check_prerequisites(version)
            return device, self.verified_rows(bundle, device), version

        def checked(result):
            device, rows, version = result
            self.update_endpoint(bundle, device, rows)
            self.play_status.set(
                f"{device.serial} · Android 12 · ARM64 · Guardian Tales {version} ({GLOBAL_BUILDS[version]})"
            )

        self.task("Checking the selected instance…", verify, checked)

    def verified_rows(self, bundle, device):
        if not bundle:
            return []
        rows = mumu_instances(self.app)
        if not any(row[2] == bundle and row[3] == device.serial for row in rows):
            raise ValueError("The selected MuMu instance moved. Retry the operation.")
        return rows

    def apks(self):
        self.prepare_instance(launch=False)

    def prepare_instance(self, *, launch):
        serial, name = self.selection()
        if serial in self.stopped_targets:
            self.boot_instance(
                self.stopped_targets[serial], serial, then=self.start if launch else self.apks
            )
            return
        self.select_target()
        bundle = self.settings.get("mumu_bundle")

        def inspect():
            version = installed_version(self.session.content)
            adb = mumu_adb(self.app)
            device = ready_device(adb, serial, app=self.app, bundle=bundle, start_stopped=True)
            rows = self.verified_rows(bundle, device)
            identity = device.identity()
            installed = game_installed(device)
            update = game_update(device, version) if installed else None
            needs_apks = not installed or update is not None
            paths = ()
            if needs_apks and (self.session.content / "installers").is_dir():
                paths = imported_apks(self.session.content)
            return adb, device, identity, needs_apks, update, rows, paths, version

        def inspected(result):
            adb, device, identity, needs_apks, update, rows, paths, version = result
            serial = device.serial
            self.update_endpoint(bundle, device, rows)
            pick_files = needs_apks and not paths
            if pick_files:
                paths = filedialog.askopenfilenames(
                    parent=self.root,
                    title=f"Select the Guardian Tales {version} APKs for {name}",
                    filetypes=[("Android game packages", ("*.apks", "*.apk")), ("All files", "*")],
                )
                if not paths:
                    self.play_status.set("Game installation cancelled.")
                    return
            if update or pick_files:
                prompt = (
                    f"Update Guardian Tales from {update.installed_version} to {version} "
                    f"on {name} ({serial}) and keep its app data?"
                    if update
                    else f"Install Guardian Tales {version} on {name} ({serial})?"
                )
                if not messagebox.askyesno(
                    "Update Guardian Tales" if update else "Install Guardian Tales",
                    prompt,
                    parent=self.root,
                ):
                    self.play_status.set(
                        "Game update cancelled." if update else "Game installation cancelled."
                    )
                    return

            def finish():
                # Keep the confirmed Android installation across the system file picker.
                if device.identity() != identity:
                    raise ValueError("The Android instance changed. Refresh MuMu and try again.")
                if paths:
                    self.report("Installing and verifying Guardian Tales…")
                    install_game(
                        adb,
                        serial,
                        paths,
                        device=device,
                        version=version,
                        allow_update=bool(update),
                    )
                if launch:
                    self.session.start_mumu(adb, serial, self.report, device=device)
                    self.report("Opening Guardian Tales…")
                    try:
                        self.session.open_game()
                    except SessionIssue as error:
                        self.session.stop()
                        raise SessionIssue(str(error), "Retry", log=error.log) from error
                    return f"Guardian Tales opened on {serial}."
                return f"Guardian Tales {version} ({GLOBAL_BUILDS[version]}) verified on {name} ({serial})."

            self.task("Preparing the selected Android instance…", finish)

        self.task("Checking the selected Android installation…", inspect, inspected)

    def restore(self):
        target = self.selection()
        if target and messagebox.askyesno(
            "Restore MuMu", f"Restore this connection on {target[0]}?", parent=self.root
        ):
            bundle = self.settings.get("mumu_bundle")

            def restore_selected():
                device = ready_device(
                    mumu_adb(self.app), target[0], app=self.app, bundle=bundle, start_stopped=True
                )
                return self.session.restore_device(device)

            self.task("Restoring MuMu…", restore_selected)

    def start(self):
        target = self.selection()
        if not target:
            return super().start()
        serial = target[0]
        if serial in self.stopped_targets:
            self.prepare_instance(launch=True)
            return
        confirmation = ["local-play", self.settings.get("mumu_bundle") or serial]
        if self.settings.get("confirmed") != confirmation:
            if not messagebox.askokcancel(
                "Play on MuMu",
                f"Play Guardian Tales on {target[1]}? Use a dedicated test instance. "
                "Play temporarily changes its routing and certificate trust and blocks external "
                "traffic during the session. Stop session restores the instance.",
                parent=self.root,
            ):
                return
            self.settings["confirmed"] = confirmation
        self.prepare_instance(launch=True)

    def observe_connection(self, device, baseline):
        started = time.monotonic()
        previous = None
        while self.session.game_device is device and not self.closing:
            try:
                counters = self.session.backend_health()["counters"]
                message = connection_progress(counters, baseline)
            except (OSError, ValueError, KeyError, HTTPException):
                message = "Local game connection status is unavailable."
            if not message:
                message = (
                    "Local routing and trust verified. Waiting for the game's first local request."
                    if time.monotonic() - started >= 15
                    else WAITING_FOR_GAME
                )
            if message != previous:
                self.observations.put((device, message))
                previous = message
            time.sleep(2)

    def poll(self):
        device = self.session.game_device
        if device is not self.observed_device:
            self.observed_device = device
            if device:
                self.connection_label.configure(text=WAITING_FOR_GAME)
                self.connection_label.pack(anchor="w", fill="x", pady=(0, 6))
                threading.Thread(
                    target=self.observe_connection,
                    args=(device, self.session.initial_counters),
                    daemon=True,
                ).start()
            else:
                self.connection_label.pack_forget()
        while not self.observations.empty():
            source, message = self.observations.get()
            if source is device:
                self.connection_label.configure(text=message)
        super().poll()


def main():
    profile = Path.home() / "Library/Application Support/SaveHeavenhold Mac Preview"
    root = tk.Tk()
    root.withdraw()
    try:
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        with StateLock(profile, filename=".launcher.lock"):
            launcher = Preview(root, profile)
            root.deiconify()
            root.mainloop()
    except Exception as error:
        messagebox.showerror(Preview.window_title, str(error), parent=root)
        root.destroy()
        return
    if launcher.restart:
        executable = launcher.package / mac_updates.EXECUTABLE
        try:
            os.execv(executable, [str(executable)])
        except OSError as error:
            messagebox.showerror(Preview.window_title, f"Reopen the updated app. {error}")


if __name__ == "__main__":
    main()
