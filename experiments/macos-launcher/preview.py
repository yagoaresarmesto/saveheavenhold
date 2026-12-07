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

from session import MacSession, default_mumu_app, endpoint, endpoints, install_game, mumu_adb

from guardian_tales.launcher.appearance import MUTED
from guardian_tales.launcher.ui import HOST, Launcher
from guardian_tales.runtime.mac_bridge import LocalDevice
from guardian_tales.runtime.state_lock import StateLock


class Preview(Launcher):
    session_class = MacSession
    settings_name = "preview-settings.json"
    window_title = "SaveHeavenhold · Mac preview"
    version_label = "macOS preview 0.2 · Apple Silicon"

    def __init__(self, root, profile):
        self.observed_device = None
        self.observations = queue.SimpleQueue()
        super().__init__(root, profile)

    def initial_cli(self):
        app = Path(self.settings.get("app") or "/Applications/MuMuPlayer Pro.app")
        if not app.is_dir():
            app = default_mumu_app((Path("/Applications"), Path.home() / "Applications"))
        self.app = app
        try:
            return Path(mumu_adb(app))
        except ValueError:
            return app / "Contents/MacOS/adb"

    def platform_description(self, target):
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
        self.check_button = self.button(
            self.apk.master, "Check instance", self.check, icon="device"
        )
        self.connection_label = self.text(self.play_page, "", 10, MUTED)
        self.connection_label.configure(justify="left", wraplength=680)

    def render(self):
        super().render()
        if self.selection() and not self.session.workers:
            self.check_button.pack(side="left", padx=(6, 0))
        else:
            self.check_button.pack_forget()
        if not self.session.game_device:
            self.connection_label.pack_forget()

    def show_targets(self, rows, preferred):
        self.choices = {HOST: None}
        self.offline.clear()
        if preferred != HOST and preferred not in rows:
            rows = [*rows, preferred]
            self.offline.add(preferred)
        self.target_menu.delete(0, "end")
        for key in [HOST, *rows]:
            if key != HOST:
                self.choices[key] = (key, "MuMuPlayer Pro")
            self.target_menu.add_radiobutton(
                label=key,
                value=key,
                variable=self.target,
                command=self.select_target,
            )
        self.target_menu.add_separator()
        self.target_menu.add_command(label="Enter ADB port…", command=self.enter_port)
        self.target.set(preferred)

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

        def found(rows):
            select = preferred
            if len(rows) == 1 and preferred == HOST and "target" not in self.settings:
                select = rows[0]
            self.show_targets(rows, select)

        notice = (
            self.mumu_status if self.tabs.select() == str(self.setup_page) else self.play_status
        )
        self.task("Finding MuMu instances…", lambda: endpoints(self.cli), found, notice=notice)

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
        if self.selection():
            self.settings["serial"] = self.selection()[0]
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
