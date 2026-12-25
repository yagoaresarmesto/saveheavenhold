# SPDX-License-Identifier: Apache-2.0
"""Shared launcher controller and portable Windows entry point."""

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from tkinter import filedialog, messagebox

from guardian_tales.content.content_pack import check
from guardian_tales.content.versions import installed_version, is_kr
from guardian_tales.launcher import dialogs, profiles, updates
from guardian_tales.launcher.dialogs import InlineStatus as InlineStatus
from guardian_tales.launcher.dialogs import UpdatePreview
from guardian_tales.launcher.dialogs import dark_title_bar as dark_title_bar
from guardian_tales.launcher.layout import HOST, LauncherView
from guardian_tales.launcher.session import (
    GameUpdateRequired,
    Session,
    SessionIssue,
    find_mumu_cli,
    imported_apks,
    install_apks,
    instances,
)
from guardian_tales.launcher.setup import (
    ACCOUNT_CHECK,
    check_region,
    content_pending,
    content_status,
    discover_drive_files,
    export_account,
    import_account,
    install_content,
    install_dump,
    retry_content,
    selected_version,
)
from guardian_tales.runtime.state_lock import StateLock


@contextmanager
def activation_event(home):
    """Share one auto-reset event between launches of this Windows profile."""
    if sys.platform != "win32":
        yield None
        return
    import ctypes

    identity = os.path.normcase(str(home.resolve())).encode("utf-8")
    name = "Local\\GuardianTalesLauncher-" + hashlib.sha256(identity).hexdigest()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.restype = ctypes.c_void_p
    ctypes.set_last_error(0)
    handle = ctypes.c_void_p(kernel.CreateEventW(None, False, False, name))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield kernel, handle, ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    finally:
        kernel.CloseHandle(handle)


def poll_activation(root, event):
    kernel, handle, _ = event
    if kernel.WaitForSingleObject(handle, 0) == 0:
        if root.state() in ("iconic", "withdrawn"):
            root.deiconify()
        target = root.grab_current() or root
        target.lift()
        target.focus_force()
    root.after(250, poll_activation, root, event)


def run_profile(root, home):
    with activation_event(home) as event:
        lock = StateLock(home, filename=".launcher.lock")
        try:
            lock.acquire()
        except RuntimeError:
            # Only handle contention on the launcher lock. Backend and account
            # errors must still reach the normal error handler.
            if event:
                kernel, handle, already_open = event
                if already_open and kernel.SetEvent(handle):
                    root.destroy()
                    return 0
            messagebox.showinfo(
                "Local launcher",
                "This profile is already open. Use Alt+Tab to switch to the existing launcher.",
                parent=root,
            )
            root.destroy()
            return 0
        try:
            launcher = Launcher(root, home)
            if event:
                poll_activation(root, event)
            root.mainloop()
            return 42 if launcher.restart else 0
        finally:
            lock.release()


class Launcher(LauncherView):
    session_class = Session
    settings_name = "launcher.json"
    window_title = "Guardian Tales · Local launcher"
    version_label = "Development build"

    update_platform = "Windows"
    updater = updates

    def update_package(self):
        package = Path(sys.executable).resolve().parent.parent
        if (package / updates.STAMP).is_file() and (package / "Launcher.exe").is_file():
            return package
        return None

    def initial_cli(self):
        return find_mumu_cli(self.settings.get("cli"))

    def open_folder(self):
        os.startfile(self.session.profile)

    def open_log(self, path):
        subprocess.Popen(["notepad.exe", str(path)])

    def platform_description(self, target):
        return f"MuMu Player 12 · Instance {target[0]}"

    def profile_path(self, label):
        return profiles.profile_path(self.home, self.base_region, label)

    def pending_region(self):
        for label in (self.region, self.other_region):
            try:
                if content_pending(self.profile_path(label) / "local/client-data"):
                    return label
            except (OSError, ValueError):
                continue
        return None

    def installed(self, label):
        try:
            content = self.profile_path(label) / "local/client-data"
            if content_pending(content) or not content_status(content):
                return False
            check_region(installed_version(content), label == "KR")
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    @property
    def other_region(self):
        return "Global" if self.region == "KR" else "KR"

    def load_profile(self, label):
        return profiles.load_profile(
            self.profile_path(label), label, self.session_class, self.settings_name
        )

    def switch_region(self, label):
        if (
            label == self.region
            or self.busy
            or self.closing
            or self.session.workers
            or self.session.game_device
        ):
            return
        if self.session.bridge_record().get("active"):
            self.play_status.set("Restore MuMu before changing regions.", warning=True)
            self.tabs.select(self.play_page)
            return
        try:
            profile = self.load_profile(label)
            profiles.write_settings(self.region_file, {"base": self.base_region, "active": label})
        except (OSError, ValueError) as error:
            messagebox.showerror("Change region", str(error), parent=self.root)
            return
        self.session, self.settings_path, self.settings = profile
        self.region = label
        self.cli = self.initial_cli()
        self.target.set(HOST)
        self.choices = {HOST: None}
        self.offline.clear()
        self.target_menu.delete(0, "end")
        self.profile_ready = None
        for status in (self.play_status, self.files_status, self.account_status, self.mumu_status):
            status.clear()
        self.render()
        self.detect()

    def __init__(self, root, profile):
        self.root = root
        self.home = profile
        self.region_file = profile / "launcher-region.json"
        self.base_region, self.region = profiles.initial_regions(profile, self.region_file)
        # A previous build allowed selecting a profile before importing any files.
        if not self.installed(self.region) and self.installed(self.other_region):
            previous = self.session_class(self.profile_path(self.region))
            if not content_pending(previous.content) and not previous.bridge_record().get("active"):
                self.region = self.other_region
        self.session, self.settings_path, self.settings = self.load_profile(self.region)
        self.cli = self.initial_cli()
        self.choices = {HOST: None}
        self.events = queue.Queue()
        self.busy = False
        self.closing = False
        self.restart = False
        self.package = self.update_package()
        self.actions = []
        self.profile_ready = None
        self.pack_state = tk.StringVar()
        self.save_state = tk.StringVar()
        self.offline = set()
        self.build_window()
        root.after(100, self.poll)
        self.detect()

    def selection(self):
        return self.choices.get(self.target.get())

    def remember(self):
        profiles.write_settings(self.settings_path, self.settings)

    def select_target(self, event=None):
        self.play_status.clear()
        self.settings["target"] = self.target.get()
        self.remember()
        self.render()

    def render(self):
        pending = False
        self.client_version = None
        try:
            pending = content_pending(self.session.content)
            content = content_status(self.session.content)
            if content:
                version = installed_version(self.session.content)
                check_region(version, self.region == "KR")
                self.client_version = version
        except (OSError, ValueError, KeyError):
            content = None
            self.pack_state.set("Incomplete installation")
        else:
            missing = 0
            if content:
                try:
                    report = json.loads(
                        (self.session.content / "import-report.json").read_text(encoding="utf-8")
                    )
                    missing = len(report.get("missing_optional_resources", []))
                except (OSError, ValueError, TypeError):
                    pass
            status = "Waiting for content"
            if pending:
                status = "Verified · ready to finish"
            elif content:
                detail = f"{missing} optional files missing" if missing else "Verified"
                status = f"{self.region} {self.client_version} · {detail}"
            self.pack_state.set(status)
        saved = (self.session.state / "server.sqlite3").is_file()
        self.refresh_controls(content=content, pending=pending, saved=saved)

    def report(self, text):
        self.events.put(("status", text))

    def report_progress(self, phase, completed, total):
        self.events.put(("progress", (phase, completed, total)))

    def show_progress(self, phase, completed, total):
        if phase == ACCOUNT_CHECK and self.feedback is self.files_status:
            self.files_status.clear()
            self.feedback = self.account_status
            self.feedback.clear()
        self.feedback.progress(phase, completed, total)

    def task(self, status, function, done=None, *, notice=None):
        if self.busy:
            return
        self.feedback.clear()
        self.feedback = notice or self.play_status
        self.busy = True
        self.show_progress(status, 0, 0)
        self.render()

        def execute():
            try:
                result = function()
                self.events.put(("done", (done, result)))
            except Exception as error:
                self.events.put(("error", error))

        threading.Thread(target=execute, daemon=True).start()

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "status":
                self.feedback.set(value)
                continue
            if kind == "progress":
                self.show_progress(*value)
                continue
            self.busy = False
            self.feedback.clear()
            if kind == "error":
                self.closing = False
                self.render()
                if self.feedback is self.play_status:
                    self.tabs.select(self.play_page)
                elif self.feedback is not self.update_status:
                    self.tabs.select(self.setup_page)
                if isinstance(value, SessionIssue):
                    self.show_issue(value)
                else:
                    detail = str(value) or "Operation failed."
                    self.feedback.set(detail.splitlines()[0][:150], warning=True)
                    self.feedback.offer(
                        "Details",
                        lambda message=detail: messagebox.showerror(
                            "Local launcher", message, parent=self.root
                        ),
                    )
            else:
                callback, result = value
                if callback:
                    callback(result)
                elif result:
                    self.feedback.set(result)
            if self.closing and not self.session.workers:
                self.root.destroy()
                return
            self.render()
        if (self.session.panel_port or self.session.game_device) and not self.busy:
            try:
                self.session.ensure_alive()
            except SessionIssue as error:
                self.task(
                    "Closing the remaining services…",
                    self.session.stop,
                    lambda _, issue=error: self.show_issue(issue),
                )
        self.root.after(200, self.poll)

    def show_issue(self, issue):
        if isinstance(issue, GameUpdateRequired):
            # Reading the installed build confirmed this instance is online.
            self.offline.discard(self.target.get())
            self.apks(update=issue)
            return
        actions = {
            "Refresh MuMu": self.detect,
            "Locate MuMu": self.pick_cli,
            "Install APK files": self.apks,
            "Restore MuMu": self.restore,
            "Open Setup": lambda: self.tabs.select(self.setup_page),
            "Open data folder": self.open_folder,
            "Open log": lambda: self.open_log(issue.log),
            "Retry": self.start,
            "Retry opening game": self.retry_open_game,
        }
        self.feedback.set(str(issue), warning=True)
        self.feedback.offer(issue.action, actions[issue.action])

    def pick_content(self, *, replace=False):
        path = filedialog.askopenfilename(
            title="Select the Drive content manifest",
            filetypes=[("Content manifest", "content-manifest.json")],
        )
        if path:
            self.import_files(path, replace=replace)

    def import_files(self, source, *, apks=None, replace=False, save=None):
        """Route imports by file identity. Only activate a verified installation."""
        if self.busy or self.closing or self.session.workers or self.session.game_device:
            return

        def prepare():
            version = selected_version(source, dump=apks is not None)
            label = "KR" if is_kr(version) else "Global"
            session = (
                self.session
                if label == self.region
                else self.session_class(self.profile_path(label))
            )
            if self.session.bridge_record().get("active") or session.bridge_record().get("active"):
                raise ValueError("Restore MuMu before changing game files.")
            self.report(f"Detected {label} {version}. Checking game files…")
            options = dict(
                progress=self.report_progress,
                replace=replace and session.content.exists(),
                expected_kr=is_kr(version),
            )
            if apks is not None:
                report = install_dump(source, apks, session.content, **options)
            else:
                if save and not replace and session.content.exists():
                    # Drive may contain a manifest for an already installed profile.
                    if not self.installed(label) or installed_version(session.content) != version:
                        raise ValueError("Select matching game files before importing the save.")
                    import_account(save, session.state)
                    return label, version, {}
                if save and not session.state.exists():
                    options["save"] = save
                report = install_content(source, session.content, **options)
            return label, version, report

        def finished(result):
            label, version, report = result
            if label != self.region:
                self.switch_region(label)
            missing = len(report.get("missing_optional_resources", []))
            self.files_status.set(
                f"{label} {version} installed. {missing} optional files missing."
                if missing
                else f"{label} {version} verified and installed."
            )

        self.task("Detecting the game version…", prepare, finished, notice=self.files_status)

    def pick_dump(self, *, replace=False):
        selection = dialogs.choose_dump()
        if selection:
            folder, paths = selection
            self.import_files(folder, apks=paths, replace=replace)

    def pick_save(self):
        path = filedialog.askopenfilename(
            title="Select the account backup", filetypes=[("Save archive", "*.zip")]
        )
        if path:
            self.task(
                "Verifying and importing the account…",
                lambda: import_account(path, self.session.state),
                lambda _: self.account_status.set("Account imported."),
                notice=self.account_status,
            )

    def export_save(self):
        path = dialogs.choose_export(self.root)
        if path:
            self.task(
                "Exporting and verifying your save…",
                lambda: export_account(self.session.state, path),
                lambda _: self.account_status.set(f"Save exported to {path}"),
                notice=self.account_status,
            )

    def drive(self):
        folder = filedialog.askdirectory(title="Select the downloaded Drive folder")
        if not folder:
            return
        folder = Path(folder)

        def choose(found):
            manifest, save = dialogs.choose_drive_files(folder, found, self.session)
            if manifest:
                self.import_files(manifest, save=save)
            elif save:
                self.task(
                    "Checking account integrity…",
                    lambda: import_account(save, self.session.state),
                    notice=self.account_status,
                )

        self.task(
            "Looking for your Drive files…",
            lambda: discover_drive_files(folder),
            choose,
            notice=(self.account_status if self.session.content.exists() else self.files_status),
        )

    def retry_installation(self):
        label = self.pending_region()
        if not label:
            self.render()
            return
        destination = self.profile_path(label) / "local/client-data"
        self.task(
            "Finishing installation…",
            lambda: retry_content(
                destination, progress=self.report_progress, expected_kr=label == "KR"
            ),
            lambda _: self.switch_region(label),
            notice=self.files_status,
        )

    def verify(self):
        self.task(
            "Verifying resource hashes…",
            lambda: check(self.session.content, progress=self.report_progress),
            lambda result: self.files_status.set(
                f"Verified {result['resource_files']:,} resources and {result['reference_files']} references."
            ),
            notice=self.files_status,
        )

    def detect(self, notice=None):
        self.cli = find_mumu_cli(self.settings.get("cli"))
        if notice is None:
            notice = (
                self.mumu_status if self.tabs.select() == str(self.setup_page) else self.play_status
            )

        def found(rows):
            self.choices = {HOST: None}
            self.offline.clear()
            self.target_menu.delete(0, "end")
            self.target_menu.add_radiobutton(
                label=HOST, value=HOST, variable=self.target, command=self.select_target
            )
            for index, name, started in rows:
                # Keep the selection key used by existing launcher profiles.
                key = f"MuMu {index} · {name}"
                self.choices[key] = (index, name)
                if started is False:
                    self.offline.add(key)
                self.target_menu.add_radiobutton(
                    label=f"{name}  ·  Instance {index}",
                    value=key,
                    variable=self.target,
                    command=self.select_target,
                )
            preferred = self.settings.get("target", HOST)
            self.target.set(preferred if preferred in self.choices else HOST)
            if preferred not in self.choices and self.profile_ready:
                if self.cli.is_file():
                    self.show_issue(
                        SessionIssue(
                            f"{preferred} was not found. Check the instance in MuMu.",
                            "Refresh MuMu",
                        )
                    )
                else:
                    self.show_issue(
                        SessionIssue("The configured MuMu tool could not be found.", "Locate MuMu")
                    )

        self.task(
            "Finding dedicated MuMu instances…", lambda: instances(self.cli), found, notice=notice
        )

    def pick_cli(self):
        path = filedialog.askopenfilename(
            title="Locate MuMu's instance tool", filetypes=[("MuMu CLI", "mumu-cli.exe")]
        )
        if path:
            self.settings["cli"] = path
            self.remember()
            self.detect()

    def apks(self, *, update=None):
        target = self.selection()
        if not target:
            return
        content = self.session.content

        def find_packages():
            version = installed_version(content)
            paths = imported_apks(content) if (content / "installers").is_dir() else ()
            return version, paths

        def confirm_install(result):
            version, paths = result
            name = target[1]
            edition = "KR" if is_kr(version) else "Global"
            if update:
                title = "Update Guardian Tales and play"
                prompt = f"Update Guardian Tales on {name} from {update.installed_version} to {version} and then play?"
            else:
                title = "Install or update Guardian Tales"
                prompt = f"Install Guardian Tales {edition} {version} on {name}? Use a dedicated offline instance."
                if not is_kr(version):
                    prompt += " An older supported Global build will be updated."
            source = (
                "The launcher will use the APKs you imported."
                if paths
                else "Select the matching base APK and splits when prompted."
            )
            if not messagebox.askyesno(
                title, f"{prompt}\n\n{source} An update keeps your app data.", parent=self.root
            ):
                self.play_status.set(
                    "Game update cancelled." if update else "Installation cancelled."
                )
                return
            if not paths:
                paths = filedialog.askopenfilenames(
                    parent=self.root,
                    title=f"Select the {edition} {version} APKs for {name}",
                    filetypes=[("Android game packages", ("*.apks", "*.apk"))],
                )
                if not paths:
                    self.play_status.set("No game files selected.")
                    return

            def finished(message):
                if update:
                    self.start()
                else:
                    self.play_status.set(message)

            operation = "Updating" if update else "Installing"
            self.task(
                f"{operation} Guardian Tales {version} on {name}…",
                lambda: install_apks(self.cli, target, paths, version=version, allow_update=True),
                finished,
            )

        self.task("Checking the selected game files…", find_packages, confirm_install)

    def restore(self):
        target = self.selection()
        if messagebox.askyesno(
            "Restore MuMu", f"Restore the interrupted preview session on {target[1]}?"
        ):
            self.task(
                "Restoring MuMu…",
                lambda: self.session.restore(self.cli, target),
                lambda _: self.feedback.set("Instance restored."),
            )

    def start(self):
        target = self.selection()
        korean = is_kr(self.client_version)
        confirmation = "confirmed_kr" if korean else "confirmed"
        if target and self.settings.get(confirmation) != list(target):
            edition = f" KR {self.client_version}" if korean else ""
            if not messagebox.askokcancel(
                "Connect dedicated instance",
                f"Play Guardian Tales{edition} on {target[1]}? Use a dedicated offline instance. "
                "Keep your online game on a separate instance. The launcher can install the game "
                "if missing and opens it when the session is ready. Stop restores temporary "
                "routing and certificate trust.",
            ):
                return
            self.settings[confirmation] = list(target)
            self.remember()
        text = (
            f"Guardian Tales opened on {target[1]}."
            if target
            else "Server ready. Open the web panel to explore the preview."
        )

        def started(_):
            self.offline.discard(self.target.get())
            self.play_status.set(text)

        self.task(
            "Starting…",
            lambda: self.session.start(self.cli, target, self.report, launch_game=bool(target)),
            started,
        )

    def retry_open_game(self):
        self.task(
            "Opening Guardian Tales…",
            self.session.open_game,
            lambda _: self.feedback.set("Guardian Tales opened on the selected instance."),
        )

    def open_panel(self):
        if self.session.panel_port:
            webbrowser.open(f"http://127.0.0.1:{self.session.panel_port}/")

    def check_updates(self):
        if self.busy or self.session.workers:
            return

        def check():
            release = updates.latest_release(self.update_platform)
            if release is None:
                return None
            return (
                release,
                self.updater.installed_details(self.package),
                self.updater.is_newer(self.package, release),
            )

        def checked(result):
            if result is None:
                self.feedback.set(
                    f"No {self.update_platform} launcher release has been published yet."
                )
                return
            release, installed, newer = result

            def install():
                if self.busy or self.session.workers:
                    return
                self.task(
                    "Downloading launcher update…",
                    lambda: self.updater.install(self.package, release, self.report),
                    self.restart_after_update,
                    notice=self.update_status,
                )

            if newer:
                self.feedback.set(f"{release.label} is available.")
                UpdatePreview(self, installed, release, install)
            else:
                self.feedback.set(
                    f"You're up to date ({self.updater.installed_label(self.package)})."
                )
                if release.notes and installed[1] == release.build:
                    self.feedback.offer(
                        "What's new", lambda: UpdatePreview(self, installed, release, None)
                    )

        self.task(
            "Checking GitHub for updates…",
            check,
            checked,
            notice=self.update_status,
        )

    def restart_after_update(self, _):
        self.restart = self.closing = True

    def stop(self):
        self.task(
            "Stopping local services…",
            self.session.stop,
            lambda _: self.feedback.set("Session stopped."),
        )

    def close(self):
        if self.busy:
            self.feedback.set("Please wait for the current operation to finish before closing.")
        elif self.session.workers:
            self.closing = True
            self.stop()
        else:
            self.root.destroy()


def main():
    portable = Path(sys.executable).resolve().parent
    if (portable.parent / "Launcher.exe").is_file():
        home = updates.installation_root(portable.parent) / "Player data"
    else:
        home = Path(os.environ["LOCALAPPDATA"]) / "Guardian Tales Launcher Preview"
    root = tk.Tk()
    try:
        home.mkdir(parents=True, exist_ok=True)
        return run_profile(root, home)
    except Exception as error:
        messagebox.showerror("Local launcher", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    sys.exit(main())
