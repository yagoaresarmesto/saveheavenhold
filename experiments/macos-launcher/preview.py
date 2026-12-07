# SPDX-License-Identifier: Apache-2.0
"""Apple Silicon launcher using the shared Play and Setup views."""

import argparse
import queue
import subprocess
import threading
import time
import tkinter as tk
from http.client import HTTPException
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

from session import (
    MacSession,
    default_mumu_app,
    endpoint,
    endpoints,
    install_game,
    mumu_adb,
    mumu_instances,
    open_instance,
)

from guardian_tales.launcher.appearance import MUTED
from guardian_tales.launcher.ui import HOST, Launcher
from guardian_tales.runtime.mac_bridge import LocalDevice
from guardian_tales.runtime.state_lock import StateLock


class Preview(Launcher):
    session_class = MacSession
    settings_name = "preview-settings.json"
    window_title = "SaveHeavenhold · Mac preview"
    version_label = "macOS preview 0.3 · Apple Silicon"

    def __init__(self, root, profile):
        self.observed_device = None
        self.observations = queue.SimpleQueue()
        self.instances = []
        super().__init__(root, profile)
        if self.project_path and self.selection():
            self.tabs.select(self.play_page)

    def initial_cli(self):
        project = self.settings.get("project")
        if project is None:
            candidate = Path.home() / "PycharmProjects/guardian-tales-local-server"
            project = (
                candidate if (candidate / "local/mac-play-session/session.json").is_file() else None
            )
        self.project_path = Path(project) if project else None
        app = Path(self.settings.get("app") or "/Applications/MuMuPlayer Pro.app")
        if not app.is_dir():
            app = default_mumu_app((Path("/Applications"), Path.home() / "Applications"))
        self.app = app
        try:
            return Path(mumu_adb(app))
        except ValueError:
            return app / "Contents/MacOS/adb"

    def platform_description(self, target):
        if self.project_path:
            return f"{self.project_path.name} · {target[0]}"
        return f"MuMuPlayer Pro · {target[0]}"

    def open_folder(self):
        folder = (
            self.project_path / "local"
            if self.project_path and self.selection()
            else self.session.profile
        )
        subprocess.Popen(["open", folder])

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
        self.check_button = self.button(
            self.apk.master, "Check instance", self.check, icon="device"
        )
        self.connection_label = self.text(self.play_page, "", 10, MUTED)
        self.connection_label.configure(justify="left", wraplength=680)

    def render(self):
        super().render()
        attached = self.session.project is not None
        self.stop_button.configure(text="Disconnect" if attached else "Stop session")
        if self.selection() and not self.session.workers and not attached:
            self.check_button.pack(side="left", padx=(6, 0))
        else:
            self.check_button.pack_forget()
        if not self.session.game_device:
            self.connection_label.pack_forget()
        if self.project_path and self.selection():
            self.setup_hint.configure(
                text="These setup controls manage the standalone launcher profile."
            )
            self.recover.pack_forget()
            self.files_ready.configure(text="Content from project")
            self.account_ready.configure(text="Save from project")
            if not self.busy and not self.session.workers and not attached:
                self.start_button.state(["!disabled"])
                self.status_label.configure(text="●  Project session", style="Busy.Status.TLabel")
        if attached:
            self.open_button.pack_forget()
            self.status_label.configure(text="●  Project connected", style="Ready.Status.TLabel")

    def set_project(self, project):
        self.project_path = project
        self.settings["project"] = str(project) if project else ""
        self.remember()
        self.play_status.clear()
        self.render()

    def pick_project(self):
        directory = filedialog.askdirectory(parent=self.root, title="Choose local server project")
        if directory:
            project = Path(directory)
            if not (project / "local/state/server.sqlite3").is_file():
                self.play_status.set(
                    "Choose the project containing local/state/server.sqlite3.", warning=True
                )
                return
            self.set_project(project)

    def show_targets(self, rows, preferred):
        labels = {serial: name for _, name, _, serial in self.instances if serial}
        rows = list(dict.fromkeys([*rows, *labels]))
        self.choices = {HOST: None}
        self.offline.clear()
        if preferred != HOST and preferred not in rows:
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
                self.target_menu.add_command(
                    label=f"Open {name}…",
                    command=lambda i=index, b=bundle: self.boot_instance(i, b),
                )
        self.target_menu.add_separator()
        self.target_menu.add_command(label="Enter ADB port…", command=self.enter_port)
        self.target_menu.add_separator()
        self.target_menu.add_command(label="Use running project…", command=self.pick_project)
        self.target_menu.add_command(
            label="Use launcher profile", command=lambda: self.set_project(None)
        )
        self.target.set(preferred)

    def boot_instance(self, index, bundle):
        def boot():
            serial = open_instance(self.app, index, bundle)
            return serial, mumu_instances(self.app)

        def opened(result):
            serial, self.instances = result
            self.show_targets([serial], serial)
            self.select_target()

        self.task("Opening the selected MuMu instance…", boot, opened)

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
            if saved_bundle and self.instances:
                select = next(
                    (
                        serial or HOST
                        for _, _, bundle, serial in self.instances
                        if bundle == saved_bundle
                    ),
                    HOST,
                )
            elif len(rows) == 1 and preferred == HOST and "target" not in self.settings:
                select = rows[0]
            self.show_targets(rows, select)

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
        rows = [key for key in self.choices if key != HOST and key not in self.offline]
        self.show_targets(rows, serial)
        self.select_target()

    def select_target(self, event=None):
        self.settings.pop("mumu_bundle", None)
        if self.selection():
            self.settings["serial"] = self.selection()[0]
            for _, _, bundle, serial in self.instances:
                if serial == self.selection()[0]:
                    self.settings["mumu_bundle"] = bundle
                    break
        super().select_target(event)

    def check(self):
        serial, _ = self.selection()

        def verify():
            release = LocalDevice(mumu_adb(self.app), serial).inspect()
            return f"{serial} · Android {release} · ARM64 · Guardian Tales 3.57.0 (431)"

        self.task("Checking the selected instance…", verify)

    def apks(self):
        serial, _ = self.selection()
        paths = filedialog.askopenfilenames(
            parent=self.root,
            title="Select one .apks archive or the base APK and its splits",
            filetypes=[("Android game packages", ("*.apks", "*.apk")), ("All files", "*")],
        )
        if paths and messagebox.askyesno(
            "Install game", f"Install the selected files on {serial}?", parent=self.root
        ):
            self.task(
                "Installing game files…", lambda: install_game(mumu_adb(self.app), serial, paths)
            )

    def restore(self):
        target = self.selection()
        if target and messagebox.askyesno(
            "Restore MuMu", f"Restore this connection on {target[0]}?", parent=self.root
        ):
            self.task(
                "Restoring MuMu…",
                lambda: self.session.restore_device(mumu_adb(self.app), target[0]),
            )

    def start(self):
        target = self.selection()
        if not target:
            return super().start()
        serial = target[0]
        if self.project_path:
            project = self.project_path
            self.select_target()

            def connect():
                self.session.attach_project(project, mumu_adb(self.app), serial)
                self.report("Opening Guardian Tales on the project's instance…")
                self.session.open_game()
                return (
                    f"Guardian Tales opened on {serial}. Choose Guest to load the project's save."
                )

            self.task("Checking the running project session…", connect)
            return
        if self.settings.get("confirmed") != serial:
            if not messagebox.askokcancel(
                "Play on MuMu",
                f"Open Guardian Tales on {serial}? The launcher starts the local server "
                "and opens the installed game. The game uses the service addresses configured in this instance.",
                parent=self.root,
            ):
                return
            self.settings["confirmed"] = serial
        self.select_target()

        def play():
            self.session.start_mumu(mumu_adb(self.app), serial, self.report)
            self.report("Opening Guardian Tales…")
            self.session.open_game()
            return f"Guardian Tales opened on {serial}."

        self.task("Starting local MuMu session…", play)

    def stop(self):
        if self.session.project:
            self.session.stop()
            self.render()
            self.play_status.set("Disconnected. PyCharm owns the project session.")
        else:
            super().stop()

    def close(self):
        if self.session.project and not self.busy:
            self.session.stop()
        super().close()

    def observe_connection(self, device, baseline):
        # The server retains counters between runs. Count only handshakes after this bridge started.
        started = time.monotonic()
        previous = None
        while self.session.game_device is device and not self.closing:
            try:
                connected = self.session.handshake_count() > baseline
            except (OSError, ValueError, KeyError, HTTPException):
                message = "Local game connection status is unavailable."
            else:
                if connected:
                    self.observations.put((device, "Local game handshake received."))
                    return
                message = (
                    "No local game handshake yet. The stock client needs local service addresses and TLS trust."
                    if time.monotonic() - started >= 15
                    else "Bridge ready · Waiting for a local game handshake…"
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
                self.connection_label.configure(
                    text="Bridge ready · Waiting for a local game handshake…"
                )
                self.connection_label.pack(anchor="w", fill="x", pady=(0, 6))
                threading.Thread(
                    target=self.observe_connection,
                    args=(device, self.session.initial_handshakes),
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
            Preview(root, profile)
            root.deiconify()
            root.mainloop()
    except Exception as error:
        messagebox.showerror("Mac launcher", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
