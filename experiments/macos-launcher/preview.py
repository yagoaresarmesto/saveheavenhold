# SPDX-License-Identifier: Apache-2.0
"""Experimental macOS launcher, using a profile separate from source installs."""

import json
import queue
import subprocess
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from session import MacSession, default_mumu_app, endpoint, endpoints, install_game, mumu_adb

from guardian_tales.launcher.setup import (
    content_pending,
    content_status,
    export_account,
    import_account,
    install_content,
    retry_content,
)
from guardian_tales.runtime.mac_bridge import LocalDevice
from guardian_tales.runtime.state_lock import StateLock


class Preview:
    def __init__(self, root, profile):
        self.root = root
        self.session = MacSession(profile)
        self.settings = profile / "preview-settings.json"
        saved = json.loads(self.settings.read_text()) if self.settings.is_file() else {}
        self.app = Path(saved["app"]) if saved.get("app") else None
        if self.app is None or not self.app.is_dir():
            self.app = default_mumu_app((Path("/Applications"), Path.home() / "Applications"))
        self.serial = tk.StringVar(value=saved.get("serial", ""))
        self.events = queue.Queue()
        self.busy = False
        self.closing = False
        self.inactive_controls = []
        root.title("SaveHeavenhold · Mac preview")
        frame = ttk.Frame(root, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="SaveHeavenhold", font=("Helvetica", 22, "bold")).pack(anchor="w")
        self.tabs = ttk.Notebook(frame)
        self.tabs.pack(fill="both", expand=True, pady=12)
        setup, play = (ttk.Frame(self.tabs, padding=14) for _ in range(2))
        self.tabs.add(setup, text="Setup")
        self.tabs.add(play, text="Play")
        self.play_page = play
        self.profile_state = ttk.Label(setup)
        self.profile_state.pack(anchor="w")
        self.button(setup, "Choose Drive folder", self.drive)
        self.button(setup, "Export save ZIP", self.export)
        self.button(setup, "Open data folder", lambda: subprocess.Popen(["open", profile]))
        self.button(play, "Choose MuMu application", self.choose_app)
        ttk.Label(
            play,
            text="Start a dedicated instance in MuMuPlayer Pro. Select its ADB address or enter the port shown by Developer → Open ADB.",
            wraplength=480,
        ).pack(anchor="w", pady=6)
        self.address = ttk.Combobox(play, textvariable=self.serial, width=34)
        self.address.pack(anchor="w")
        self.inactive_controls.append(self.address)
        bar = ttk.Frame(play)
        bar.pack(anchor="w", pady=6)
        self.button(bar, "Refresh MuMu", self.refresh, side="left")
        self.button(bar, "Install APK files", self.install, side="left")
        self.button(bar, "Check instance", self.check, side="left")
        self.button(play, "Start local MuMu session", self.start_mumu)
        self.button(play, "Start server only", self.start_host)
        self.recover = self.button(play, "Restore interrupted connection", self.restore)
        self.panel = ttk.Button(play, text="Open web panel", command=self.open_panel)
        self.panel.pack(anchor="w", pady=2)
        self.stop = ttk.Button(play, text="Stop session", command=self.stop_session)
        self.stop.pack(anchor="w", pady=2)
        self.status = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.status, wraplength=510).pack(anchor="w")
        self.render()
        if self.ready():
            self.tabs.select(play)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)
        if self.app.is_dir():
            self.refresh()

    def button(self, parent, label, action, side="top"):
        button = ttk.Button(parent, text=label, command=action)
        button.pack(side=side, anchor="w", pady=2, padx=(0, 4))
        self.inactive_controls.append(button)
        return button

    def ready(self):
        return bool(
            content_status(self.session.content)
            and (self.session.state / "server.sqlite3").is_file()
        )

    def render(self):
        active = bool(self.session.workers)
        for widget in self.inactive_controls:
            widget.state(["disabled"] if self.busy or active else ["!disabled"])
        self.panel.state(
            ["!disabled"] if self.session.panel_port and not self.busy else ["disabled"]
        )
        self.stop.state(["!disabled"] if active and not self.busy else ["disabled"])
        if not self.session.recovery.is_file():
            self.recover.state(["disabled"])
        self.profile_state.configure(
            text=(
                "Game files and account ready"
                if self.ready()
                else "Choose the folder containing the game files and save ZIP."
            )
        )

    def task(self, title, function, done=None):
        if self.busy:
            return
        self.busy = True
        self.status.set(title)
        self.render()

        def run():
            try:
                result = function()
                self.events.put(("done", result, done))
            except Exception as error:
                self.events.put(("error", str(error), None))

        threading.Thread(target=run, daemon=True).start()

    def report(self, text):
        self.events.put(("status", text, None))

    def poll(self):
        while not self.events.empty():
            kind, value, done = self.events.get()
            if kind == "status":
                self.status.set(value)
                continue
            self.busy = False
            if kind == "error":
                self.closing = False
                self.status.set(value)
            elif done:
                done(value)
            else:
                self.status.set(value or "Done.")
            self.render()
        if self.closing and not self.busy:
            if self.session.workers:
                self.stop_session()
            else:
                self.root.destroy()
                return
        if self.session.panel_port and not self.busy:
            try:
                self.session.ensure_alive()
            except RuntimeError as error:
                self.stop_session(str(error))
        self.root.after(150, self.poll)

    def remember(self):
        temporary = self.settings.with_suffix(".tmp")
        temporary.write_text(json.dumps({"app": str(self.app), "serial": self.serial.get()}))
        temporary.replace(self.settings)

    def choose_app(self):
        path = filedialog.askopenfilename(
            title="Choose MuMuPlayer Pro",
            initialdir="/Applications",
            filetypes=[("Mac applications", "*.app")],
        )
        if path:
            self.app = Path(path)
            self.remember()
            self.refresh()

    def refresh(self):
        def found(rows):
            self.address.configure(values=rows)
            if len(rows) == 1 and not self.serial.get():
                self.serial.set(rows[0])
            self.status.set(
                f"Found {len(rows)} connected local instance(s)."
                if rows
                else "Enter the port shown in MuMu under Developer → Open ADB."
            )

        self.task("Looking for MuMu instances…", lambda: endpoints(mumu_adb(self.app)), found)

    def device_task(self, title, action, confirm=None):
        try:
            serial = endpoint(self.serial.get())
            adb = mumu_adb(self.app)
        except Exception as error:
            self.status.set(str(error))
            return
        if confirm and not confirm(serial):
            return
        self.remember()
        self.task(title, lambda: action(adb, serial))

    def check(self):
        def check(adb, serial):
            android = LocalDevice(adb, serial).inspect()
            return f"Verified {serial}: Android {android}, ARM64, Guardian Tales 3.57.0 (431)."

        self.device_task("Checking the selected instance…", check)

    def install(self):
        paths = filedialog.askopenfilenames(
            parent=self.root,
            title="Select one .apks archive or the base APK and its splits",
            filetypes=[("Android game packages", ("*.apks", "*.apk")), ("All files", "*")],
        )
        if not paths:
            return
        selection = Path(paths[0]).name if len(paths) == 1 else f"{len(paths)} selected files"
        self.device_task(
            "Installing the game…",
            lambda adb, serial: install_game(adb, serial, paths),
            confirm=lambda serial: messagebox.askyesno(
                "Install game", f"Install {selection} on {serial}?", parent=self.root
            ),
        )

    def drive(self):
        directory = filedialog.askdirectory(title="Choose Drive folder")
        if not directory:
            return
        folder = Path(directory)

        def prepare():
            if content_pending(self.session.content):
                retry_content(self.session.content)
            has_content = bool(content_status(self.session.content))
            save = None
            if not (self.session.state / "server.sqlite3").exists():
                saves = list(folder.glob("guardian-tales-save-import-*.zip"))
                if len(saves) != 1:
                    raise ValueError(
                        "Place exactly one guardian-tales-save-import-*.zip in the selected folder."
                    )
                save = saves[0]
            if not has_content:
                manifest = folder / "content-manifest.json"
                if not manifest.is_file():
                    raise ValueError(
                        "Choose the folder containing content-manifest.json and its ZIP parts."
                    )

                def progress(phase, count, total):
                    if not total or count % 100 == 0 or count == total:
                        self.report(f"{phase} · {count:,} / {total:,}" if total else phase)

                install_content(manifest, self.session.content, save=save, progress=progress)
            elif save:
                import_account(save, self.session.state)
            if not self.ready():
                raise ValueError("Setup is incomplete. Check your game files and local account.")

        def prepared(_):
            self.tabs.select(self.play_page)
            self.status.set("Game files and account ready.")

        self.task("Checking the Drive folder…", prepare, prepared)

    def export(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".zip", initialfile="guardian-tales-save-import-mac.zip"
        )
        if path:
            self.task(
                "Exporting the local save…",
                lambda: export_account(self.session.state, path) or "Save ZIP exported.",
            )

    def start_mumu(self):
        def start(adb, serial):
            self.session.start_mumu(adb, serial, self.report)
            return "Android reached the local backend. Lobby access requires a locally configured game instance."

        self.device_task("Preparing the local MuMu session…", start)

    def start_host(self):
        self.task(
            "Starting local services…",
            lambda: self.session.start(None, None, self.report)
            or "Local server ready. Choose Open web panel.",
        )

    def restore(self):
        self.device_task("Restoring the connection…", self.session.restore_device)

    def open_panel(self):
        if self.session.panel_port:
            webbrowser.open(f"http://127.0.0.1:{self.session.panel_port}/")

    def stop_session(self, notice="Session stopped."):
        def stop():
            self.session.stop()
            if self.session.recovery.exists():
                return "Connection recovery is pending. Select the same instance and choose Restore interrupted connection."
            return notice

        self.task("Stopping local services…", stop)

    def close(self):
        self.closing = True
        if self.busy:
            self.status.set("Waiting for the current operation before closing…")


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
