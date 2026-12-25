# SPDX-License-Identifier: Apache-2.0
"""Portable Windows setup and session control."""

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
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from guardian_tales.content.content_pack import check
from guardian_tales.content.versions import KOREA, KR_VERSION, installed_version, is_kr
from guardian_tales.launcher import updates
from guardian_tales.launcher.appearance import (
    BG,
    CARD,
    EDGE,
    FEATURE,
    FG,
    FONT,
    HEADER,
    LILAC,
    MINT,
    MUTED,
    Appearance,
)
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
    export_account,
    import_account,
    install_content,
    install_dump,
    retry_content,
    selected_version,
)
from guardian_tales.runtime.state_lock import StateLock

HOST = "Server only"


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


def dark_title_bar(root):
    if sys.platform == "win32":
        import ctypes

        hwnd = ctypes.c_void_p(int(root.wm_frame(), 0))
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        # Older Windows versions ignore unsupported frame attributes.
        use_dark = ctypes.c_int(1)
        caption = ctypes.c_uint32(int.from_bytes(bytes.fromhex(HEADER[1:]), "little"))
        set_attribute(hwnd, 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark))
        set_attribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))


class InlineStatus(tk.Frame):
    """Show an operation and its recovery action beside the control that started it."""

    def __init__(self, parent, *, replaces=None):
        super().__init__(parent, bg=parent["bg"])
        self.replaces = replaces
        self.columnconfigure(0, weight=1)
        self.label = tk.Label(
            self, bg=self["bg"], fg=MUTED, font=(FONT, 10), anchor="w", justify="left", width=1
        )
        self.label.grid(row=0, column=0, sticky="ew")
        self.label.bind("<Configure>", lambda e: self.label.configure(wraplength=max(1, e.width)))
        self.action = ttk.Button(self, style="Control.TButton")
        self.track = tk.Frame(self, height=9, bg=EDGE)
        self.bar = ttk.Progressbar(self.track, style="Launcher.Horizontal.TProgressbar")
        self.bar.place(relwidth=1, relheight=1)

    def set(self, text, *, warning=False):
        if self.replaces is not None:
            self.replaces.pack_forget()
        self.master.pack_propagate(True)
        self.label.configure(text=text, fg="#ffcc91" if warning else MUTED)
        self.pack(fill="x", pady=(5, 0))

    def progress(self, phase, completed, total):
        self.track.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 1))
        if total:
            self.bar.stop()
            self.bar.configure(mode="determinate", maximum=total, value=completed)
            self.set(f"{phase} · {completed:,} / {total:,}")
        else:
            self.bar.configure(mode="indeterminate")
            self.bar.start(14)
            self.set(phase)

    def clear(self):
        self.bar.stop()
        self.track.grid_remove()
        self.action.grid_remove()
        self.pack_forget()
        self.master.pack_propagate(False)
        self.master.configure(height=1)
        if self.replaces is not None:
            self.replaces.pack(anchor="w")

    def offer(self, label, command):
        self.action.configure(text=label, command=command)
        self.action.grid(row=0, column=1, padx=(10, 0), sticky="e")


class UpdatePreview(tk.Toplevel):
    """Compare the local launcher with the selected GitHub release before downloading."""

    def __init__(self, launcher, installed, release, install):
        root = launcher.root
        super().__init__(root, bg=BG, padx=22, pady=18)
        self.withdraw()
        self.title(f"{launcher.update_platform} launcher update")
        if root.winfo_viewable():
            self.transient(root)
        self.bind("<Escape>", lambda _: self.destroy())
        text = launcher.text
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", pady=(0, 14))
        title = "Update available" if install else "You're up to date"
        text(header, title, 16, FG, True).pack(side="left")
        size = f"{release.size / (1024 * 1024):.1f} MB"
        text(header, f"{launcher.update_platform}  ·  {size}", 10, MUTED).pack(side="right")

        versions = tk.Frame(self, bg=FEATURE, padx=16, pady=12)
        versions.pack(fill="x")
        versions.columnconfigure((0, 2), weight=1, uniform="version")
        text(versions, "→", 16, MUTED).grid(row=0, column=1, rowspan=2, padx=16)
        for column, caption, version, build, color in (
            (0, "Installed", *installed, FG),
            (2, "Available", release.version, release.build, MINT),
        ):
            text(versions, caption, 10, MUTED).grid(row=0, column=column, sticky="w")
            label = f"Build {build}"
            if version:
                label = f"{version}   ·   {label}" if build else version
            text(versions, label, 12, color, True).grid(row=1, column=column, sticky="w")

        text(self, "What's new", 12, FG, True).pack(anchor="w", pady=(16, 8))
        footer = tk.Frame(self, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(0, 2))
        self.confirm = None
        if install:

            def confirmed():
                self.destroy()
                install()

            self.confirm = ttk.Button(
                footer, text="Update & restart", style="Main.TButton", command=confirmed
            )
            self.confirm.pack(side="right", padx=(10, 0))
            text(
                self, "Your account, game files and emulator settings will be kept.", 10, MUTED
            ).pack(side="bottom", anchor="w", pady=12)
        self.cancel = ttk.Button(
            footer,
            text="Later" if install else "Close",
            style="Control.TButton",
            command=self.destroy,
        )
        self.cancel.pack(side="right")

        panel = tk.Frame(self, bg=CARD)
        panel.pack(fill="both", expand=True, pady=(0, 0 if install else 14))
        self.notes = tk.Text(
            panel,
            bg=CARD,
            fg=FG,
            font=(FONT, 11),
            wrap="word",
            width=56,
            height=8,
            padx=12,
            pady=10,
            spacing3=5,
            bd=0,
            highlightthickness=0,
            takefocus=False,
        )
        scroll = ttk.Scrollbar(panel, command=self.notes.yview)
        self.notes.configure(yscrollcommand=scroll.set)
        self.notes.insert("1.0", release.notes or "No release notes were provided for this build.")
        self.notes.configure(state="disabled")
        scroll.pack(side="right", fill="y")
        self.notes.pack(fill="both", expand=True)
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), min(
            self.winfo_reqheight(), self.winfo_screenheight() - 90
        )
        self.minsize(width, height)
        if root.winfo_viewable():
            x = root.winfo_rootx() + (root.winfo_width() - width) // 2
            y = root.winfo_rooty() + (root.winfo_height() - height) // 2
            self.geometry(f"{width}x{height}+{x}+{y}")
        dark_title_bar(self)
        self.deiconify()
        self.grab_set()
        self.cancel.focus_set()


class Launcher:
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
        profile = self.home if label == self.base_region else self.home / "regions" / label
        if profile != self.home and profile.resolve() != self.home.resolve() / "regions" / label:
            raise ValueError("The region directory must stay inside the launcher profile.")
        return profile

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
        profile = self.profile_path(label)
        profile.mkdir(parents=True, exist_ok=True)
        session = self.session_class(profile)
        settings_path = profile / self.settings_name
        settings = (
            json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
        )
        if not isinstance(settings, dict):
            raise ValueError("Invalid launcher settings.")
        if label == "KR":
            # Keep the KR certificate directory even while Setup repairs an incomplete profile.
            session.client_version = KR_VERSION
            try:
                version = installed_version(session.content)
            except (OSError, ValueError):
                pass
            else:
                if is_kr(version):
                    session.client_version = version
        return session, settings_path, settings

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
            marker = self.region_file.with_suffix(".tmp")
            marker.write_text(
                json.dumps({"base": self.base_region, "active": label}), encoding="utf-8"
            )
            marker.replace(self.region_file)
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
        if self.region_file.is_file():
            marker = json.loads(self.region_file.read_text(encoding="utf-8"))
            self.base_region, self.region = marker["base"], marker["active"]
            if any(label not in ("Global", "KR") for label in (self.region, self.base_region)):
                raise ValueError("Invalid launcher region.")
        else:
            # Keep existing Global installations and standalone KR profiles in place.
            try:
                legacy = installed_version(profile / "local/client-data")
            except (OSError, ValueError, KeyError):
                legacy = None
            self.base_region = self.region = "KR" if is_kr(legacy) else "Global"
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
        root.title(self.window_title)
        if sys.platform == "win32":
            root.iconbitmap(default=str(Path(__file__).with_name("launcher.ico")))
        root.configure(bg=BG)
        self.appearance = Appearance(root)
        masthead = tk.Frame(root, bg=HEADER, padx=26, pady=9)
        masthead.pack(fill="x")
        masthead.columnconfigure((0, 2), weight=1, uniform="side")
        brand = tk.Frame(masthead, bg=HEADER)
        brand.grid(row=0, column=0, sticky="w")
        tk.Label(brand, image=self.appearance.icons["brand", "light"], bg=HEADER, bd=0).grid(
            row=0, column=0, rowspan=2, padx=(0, 10)
        )
        self.text(brand, "Guardian Tales", 17, FG, True).grid(row=0, column=1, sticky="sw")
        self.text(brand, "Local launcher", 9, MUTED).grid(row=1, column=1, sticky="nw")
        context = tk.Frame(masthead, bg=HEADER)
        context.grid(row=0, column=2, sticky="e")
        self.status_label = ttk.Label(context, background=HEADER)
        self.status_label.pack(side="right")
        nav = tk.Frame(masthead, bg=HEADER)
        nav.grid(row=0, column=1, padx=16)

        footer = tk.Frame(root, bg=HEADER, padx=24, pady=7)
        footer.pack(side="bottom", fill="x")
        tk.Frame(root, height=1, bg=EDGE).pack(side="bottom", fill="x")
        version = self.version_label
        if self.package:
            try:
                version = self.updater.installed_label(self.package)
            except (OSError, ValueError):
                version = self.version_label
        self.text(footer, version, 10, MUTED).pack(side="left")
        folder = self.button(
            footer, "Open data folder", self.open_folder, style="Link", icon="open"
        )
        folder.pack(side="right", padx=(12, 0))
        if self.package:
            self.button(
                footer, "Check for updates", self.check_updates, style="Link", icon="update"
            ).pack(side="right")
        update_area = tk.Frame(root, bg=BG, padx=26)
        update_area.pack(side="bottom", fill="x")
        self.update_status = InlineStatus(update_area)
        self.tabs = ttk.Notebook(root, style="Launcher.TNotebook", takefocus=False)
        self.tabs.pack(fill="both", expand=True, padx=26, pady=(14, 16))
        self.play_page = tk.Frame(self.tabs, bg=BG)
        self.setup_page = tk.Frame(self.tabs, bg=BG)
        self.navigation = tk.StringVar()
        for title, page, icon in (
            ("Play", self.play_page, "play"),
            ("Setup", self.setup_page, "setup"),
        ):
            self.tabs.add(page, text=title, underline=0)
            ttk.Radiobutton(
                nav,
                text=title,
                image=self.appearance.icons[icon, "light"],
                compound="left",
                variable=self.navigation,
                value=str(page),
                style="Nav.TRadiobutton",
                command=lambda selected=page: self.tabs.select(selected),
            ).pack(side="left", padx=2)
        self.region_button = ttk.Menubutton(context, style="Region.TMenubutton", width=0)
        menu = tk.Menu(
            self.region_button,
            tearoff=False,
            font=(FONT, 10),
            bg=CARD,
            fg=FG,
            activebackground="#403952",
            activeforeground=FG,
        )
        self.region_button.configure(menu=menu)
        for label in ("Global", "KR"):
            menu.add_command(
                label=label, command=lambda selected=label: self.switch_region(selected)
            )
        self.tabs.bind("<<NotebookTabChanged>>", lambda _: self.navigation.set(self.tabs.select()))
        self.tabs.enable_traversal()
        self.build_play()
        self.build_setup()
        self.feedback = self.play_status
        self.render()
        root.update_idletasks()
        dark_title_bar(root)
        # Reserve room for wrapped feedback and a recovery action at the current display scale.
        notice_height = self.play_status.label.winfo_reqheight() * 2
        height = max(485, root.winfo_reqheight() + notice_height)
        root.minsize(max(680, root.winfo_reqwidth()), height)
        preferred = min(
            round(850 * max(1, self.appearance.scale)), int(root.winfo_screenwidth() * 0.9)
        )
        root.geometry(f"{max(preferred, root.winfo_reqwidth())}x{height}")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)
        self.detect()

    def build_play(self):
        session_area = tk.Frame(self.play_page, bg=BG)
        session_area.pack(expand=True, fill="x", pady=(5, 10))
        card = self.card(session_area, feature=True)
        top = tk.Frame(card, bg=FEATURE)
        top.pack(fill="x")
        bar = tk.Frame(top, bg=FEATURE)
        bar.pack(side="right", padx=(10, 0))
        self.start_button = self.button(
            bar, "Start local session", self.start, style="Main", icon="play"
        )
        self.open_button = self.button(
            bar, "Open web panel", self.open_panel, style="Main", icon="panel"
        )
        self.stop_button = self.button(bar, "Stop session", self.stop, icon="stop")
        self.stop_button.configure(style="Stop.Feature.Control.TButton")
        for primary in (self.start_button, self.open_button):
            primary.configure(width=15)
        self.destination_icon = self.icon_tile(top, "device", "Busy")
        self.destination_icon.pack(side="left", padx=(0, 14))
        destination = tk.Frame(top, bg=FEATURE)
        destination.pack(side="left", fill="x", expand=True)
        self.text(destination, "Session destination", 10, LILAC, True).pack(anchor="w")
        self.target = tk.StringVar(value=HOST)
        self.selector = ttk.Menubutton(destination, style="Target.TMenubutton", width=0)
        self.target_font = font.Font(
            root=self.root, font=self.appearance.style.lookup("Target.TMenubutton", "font")
        )
        self.target_inset = self.selector.winfo_reqwidth()
        self.selector.pack(anchor="w")
        self.target_menu = tk.Menu(
            self.selector,
            tearoff=False,
            font=(FONT, 11),
            bg=CARD,
            fg=FG,
            selectcolor=MINT,
            activebackground="#403952",
            activeforeground=FG,
        )
        self.selector.configure(menu=self.target_menu)
        self.platform = self.text(destination, "", 10, MUTED)
        self.platform.configure(justify="left")
        self.platform.pack(anchor="w", pady=(1, 0))
        destination.bind("<Configure>", lambda _: self.fit_destination())
        card_area = tk.Frame(card, bg=FEATURE)
        card_area.pack(fill="x", padx=(self.destination_icon.winfo_reqwidth() + 14, 0))
        self.play_status = InlineStatus(card_area)
        self.rule(card, (16, 12))
        bottom = tk.Frame(card, bg=FEATURE)
        bottom.pack(fill="x")
        bottom.columnconfigure(0, weight=1)
        readiness = tk.Frame(bottom, bg=FEATURE)
        readiness.grid(row=0, column=0, sticky="w")
        self.files_ready = self.text(readiness, "", 10, MINT)
        self.files_ready.pack(side="left")
        tk.Frame(readiness, bg="#504b66", width=1, height=14).pack(side="left", padx=14)
        self.account_ready = self.text(readiness, "", 10, MINT)
        self.account_ready.pack(side="left")
        tools = tk.Frame(bottom, bg=FEATURE)
        tools.grid(row=0, column=1, sticky="e")
        self.button(tools, "Refresh MuMu", self.detect, icon="refresh").pack(side="left")
        self.apk = self.button(tools, "Install / update APKs", self.apks, icon="install")
        self.recover = self.button(tools, "Restore MuMu", self.restore, icon="restore")

        def fit_tools(_):
            # macOS can show an extra instance action. Wrap before it crowds the checks.
            stacked = (
                readiness.winfo_reqwidth() + tools.winfo_reqwidth() + 16 > bottom.winfo_width()
            )
            if stacked != (tools.grid_info()["row"] == 1):
                if stacked:
                    tools.grid_configure(row=1, column=0, sticky="w", pady=(10, 0))
                else:
                    tools.grid_configure(row=0, column=1, sticky="e", pady=0)

        bottom.bind("<Configure>", fit_tools)
        readiness.bind("<Configure>", fit_tools)
        tools.bind("<Configure>", fit_tools)

    def fit_destination(self):
        target = self.selection()
        name = target[1] if target else HOST
        width = self.selector.master.winfo_width()
        if width > 1:
            self.platform.configure(wraplength=width)
            available = width - self.target_inset
            if self.target_font.measure(name) > available:
                # Shorten the display only. The menu and the saved target keep the full name.
                left, right = 0, len(name)
                while left < right:
                    mid = (left + right + 1) // 2
                    if self.target_font.measure(name[:mid] + "…") <= available:
                        left = mid
                    else:
                        right = mid - 1
                name = name[:left].rstrip() + "…"
        self.selector.configure(text=name)

    def build_setup(self):
        top = tk.Frame(self.setup_page, bg=BG)
        top.pack(fill="x", pady=(16, 15))
        intro = tk.Frame(top, bg=BG)
        intro.pack(side="left", fill="x", expand=True)
        self.setup_heading = self.text(intro, "Set up your launcher", 23, FG, True)
        self.setup_heading.pack(anchor="w")
        self.setup_hint = self.text(
            intro, "Select your game dump and APKs, then import your account ZIP.", 10, MUTED
        )
        self.setup_hint.pack(anchor="w", pady=(1, 0))
        self.drive_button = self.button(
            top, "Choose Drive folder", self.drive, style="Main", icon="folder"
        )
        for title, var, icon in (
            ("Game files", self.pack_state, "files"),
            ("Local account", self.save_state, "account"),
            ("MuMu Player", None, "device"),
        ):
            setup = self.card(self.setup_page, pady=(0, 7))
            row = tk.Frame(setup, bg=CARD)
            row.pack(fill="x")
            badge = self.icon_tile(row, icon, "Busy")
            badge.pack(side="left", padx=(0, 12))
            detail = tk.Frame(row, bg=CARD)
            detail.pack(side="left")
            self.text(detail, title, 11, FG, True).pack(anchor="w")
            if var is not None:
                state_label = tk.Label(
                    detail, textvariable=var, bg=CARD, fg=MUTED, font=(FONT, 10), bd=0
                )
                state_label.pack(anchor="w")
            else:
                self.emulator_state = self.text(detail, "", 10, MUTED)
                self.emulator_state.pack(anchor="w")
            if var is self.pack_state:
                self.dump_button = self.button(
                    row, "Select game folder", self.pick_dump, style="Main"
                )
                self.content_button = self.button(row, "Select manifest", self.pick_content)
                self.change_button = ttk.Menubutton(
                    row, text="Change game files", style="Change.TMenubutton"
                )
                self.actions.append(self.change_button)
                change_menu = tk.Menu(self.change_button, tearoff=False)
                change_menu.add_command(
                    label="Game folder and APKs…", command=lambda: self.pick_dump(replace=True)
                )
                change_menu.add_command(
                    label="Prepared content manifest…",
                    command=lambda: self.pick_content(replace=True),
                )
                self.change_button.configure(menu=change_menu)
                self.verify_button = self.button(row, "Verify content", self.verify)
                self.retry_button = self.button(
                    row, "Retry installation", self.retry_installation, style="Main"
                )
            elif var is self.save_state:
                self.save_button = self.button(row, "Select save ZIP", self.pick_save)
                self.export_button = self.button(row, "Export save ZIP", self.export_save)
            else:
                self.button(row, "Locate MuMu", self.pick_cli).pack(side="right")
            area = tk.Frame(setup, bg=CARD)
            area.pack(fill="x")
            if var is self.pack_state:
                self.files_status = InlineStatus(area, replaces=state_label)
                self.files_icon = badge
            elif var is self.save_state:
                self.account_status = InlineStatus(area, replaces=state_label)
                self.account_icon = badge
            else:
                self.mumu_status = InlineStatus(area, replaces=self.emulator_state)
                self.mumu_icon = badge

    def icon_tile(self, parent, icon, tone):
        return ttk.Label(
            parent,
            image=self.appearance.icons[icon, "light"],
            background=parent["bg"],
            style=f"{tone}.Status.TLabel",
            padding=(9, 8),
            anchor="center",
        )

    def card(self, parent, *, feature=False, pady=0):
        surface = ttk.Frame(
            parent,
            style="Feature.TFrame" if feature else "Card.TFrame",
            padding=(22, 18) if feature else (15, 8),
        )
        surface.pack(fill="x", pady=pady)
        inner = tk.Frame(surface, bg=FEATURE if feature else CARD)
        inner.pack(fill="both", expand=True)
        return inner

    def rule(self, parent, pady):
        tk.Frame(parent, bg=EDGE, height=1).pack(fill="x", pady=pady)

    def text(self, parent, value, size, color, bold=False):
        return tk.Label(
            parent,
            text=value,
            bg=parent["bg"],
            fg=color,
            anchor="w",
            bd=0,
            font=(FONT, size, "bold" if bold else "normal"),
        )

    def button(self, parent, label, action, style="Control", *, icon=None):
        surface = {CARD: "Card.", FEATURE: "Feature."}.get(parent["bg"], "")
        btn = ttk.Button(parent, text=label, command=action, style=surface + style + ".TButton")
        if icon:
            icons = self.appearance.icons
            btn.configure(
                image=(
                    icons[icon, "dark" if style == "Main" else "light"],
                    "disabled",
                    icons[icon, "light"],
                ),
                compound="left",
            )
        self.actions.append(btn)
        return btn

    def selection(self):
        return self.choices.get(self.target.get())

    def remember(self):
        path = self.settings_path.with_suffix(".tmp")
        path.write_text(json.dumps(self.settings), encoding="utf-8")
        path.replace(self.settings_path)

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
        self.save_state.set("Working copy ready" if saved else "Waiting for a save")
        running = bool(self.session.workers or self.session.game_device)
        if content and not pending and self.installed(self.other_region):
            self.region_button.configure(
                text=self.region, state="disabled" if self.busy or running else "normal"
            )
            self.region_button.pack(side="left", padx=(0, 12))
        else:
            self.region_button.pack_forget()
        if running and saved:
            self.save_state.set("Stop the session to export your save")
        ready = bool(content and saved and not pending)
        restore_needed = (
            self.selection()
            and not running
            and not self.busy
            and self.session.bridge_record().get("active")
        )
        if self.profile_ready is None or ready != self.profile_ready:
            self.tabs.select(self.play_page if ready else self.setup_page)
            self.profile_ready = ready
        self.setup_heading.configure(
            text="Installation settings" if ready else "Set up your launcher"
        )
        setup_hint = "Select your game folder and APKs, then import your account ZIP."
        if running:
            setup_hint = "Stop the session to change your game files."
        elif content and not pending:
            setup_hint = "Use Change game files to update or add a region."
        self.setup_hint.configure(text=setup_hint)
        self.emulator_state.configure(
            text=(
                "Emulator tool detected"
                if self.cli.is_file()
                else "Locate the emulator to play on Android"
            )
        )
        target = self.selection()
        self.fit_destination()
        self.destination_icon.configure(
            image=self.appearance.icons["device" if target else "server", "light"]
        )
        if target:
            platform = self.platform_description(target)
            if self.target.get() in self.offline and not running:
                platform += "  ·  Offline — start this instance in MuMu, then refresh"
        else:
            platform = "Local backend and web panel"
        self.platform.configure(text=platform)
        files = (
            f"✓ {self.region} {self.client_version} verified"
            if content and not pending
            else "Game files pending"
        )
        account = "✓ Account ready" if saved else "Account pending"
        self.files_ready.configure(text=files, fg=MINT if content and not pending else MUTED)
        self.account_ready.configure(text=account, fg=MINT if saved else MUTED)
        for badge, complete in (
            (self.files_icon, bool(content and not pending)),
            (self.account_icon, saved),
            (self.mumu_icon, self.cli.is_file()),
        ):
            badge.configure(style="Ready.Status.TLabel" if complete else "Busy.Status.TLabel")
        if self.busy:
            state, tone = "Working…", "Busy"
        elif self.session.panel_port:
            state, tone = "Session active", "Ready"
        elif restore_needed:
            state, tone = "Recovery needed", "Attention"
        elif ready and self.target.get() in self.offline:
            state, tone = "Instance offline", "Attention"
        elif ready:
            state, tone = "Ready to start", "Ready"
        else:
            state, tone = "Setup required", "Attention"
        self.status_label.configure(text=f"●  {state}", style=f"{tone}.Status.TLabel")
        for widget in self.actions:
            widget["state"] = "disabled" if self.busy or running else "normal"
        for button in (
            self.retry_button,
            self.dump_button,
            self.content_button,
            self.change_button,
            self.verify_button,
        ):
            button.pack_forget()
        retry = self.pending_region()
        if retry:
            self.retry_button.configure(text=f"Retry {retry} installation")
            self.retry_button.pack(side="right")
        elif self.session.content.exists():
            self.verify_button.pack(side="right")
            if content:
                self.change_button.pack(side="right", padx=(0, 8))
        else:
            self.content_button.pack(side="right")
            self.dump_button.pack(side="right", padx=(0, 8))
        if self.session.state.exists():
            self.save_button.pack_forget()
        else:
            self.save_button.pack(side="right")
        if saved:
            self.export_button.pack(side="right")
        else:
            self.export_button.pack_forget()
        if retry or (content and saved):
            self.drive_button.pack_forget()
        else:
            self.drive_button.pack(side="right")
        self.selector["state"] = "disabled" if self.busy or running else "normal"
        self.start_button["text"] = "Play" if self.selection() else "Start local session"
        self.start_button["state"] = (
            "normal"
            if content and saved and not pending and not running and not self.busy
            else "disabled"
        )
        self.open_button["state"] = (
            "normal" if self.session.panel_port and not self.busy else "disabled"
        )
        self.stop_button["state"] = "normal" if running and not self.busy else "disabled"
        if running:
            self.start_button.pack_forget()
            self.open_button.pack(side="right")
            self.stop_button.pack(side="right", padx=(0, 8))
        else:
            self.open_button.pack_forget()
            self.stop_button.pack_forget()
            self.start_button.pack(side="right")
        self.verify_button["state"] = (
            "normal"
            if self.session.content.exists() and not running and not self.busy
            else "disabled"
        )
        # An empty profile has no package identity. Never fall back to a Global APK here.
        self.apk["state"] = (
            "normal"
            if self.selection() and content and not pending and not running and not self.busy
            else "disabled"
        )
        if self.selection() and not running:
            self.apk.pack(side="left", padx=(6, 0))
        else:
            self.apk.pack_forget()
        if restore_needed:
            self.recover.pack(side="left", padx=(6, 0))
        else:
            self.recover.pack_forget()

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
        folder = filedialog.askdirectory(title="Select your Global or KR game folder")
        if not folder:
            return
        dump = Path(folder)
        apk_dir = next(
            (
                path
                for path in (dump / "APKs", dump / "apk", dump / KOREA.package / "APKs")
                if path.is_dir()
            ),
            dump,
        )
        paths = filedialog.askopenfilenames(
            title="Select base.apk AND its splits, or one complete APKS archive",
            initialdir=str(apk_dir),
            filetypes=[("Android game packages", ("*.apk", "*.apks"))],
        )
        if paths:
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
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export your local save",
            initialdir=Path.home(),
            initialfile=f"guardian-tales-save-import-{stamp}.zip",
            defaultextension=".zip",
            filetypes=[("Save archive", "*.zip")],
        )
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

        def discover():
            manifests, saves = [], []
            for directory, subdirs, names in os.walk(folder):
                subdirs[:] = [
                    s
                    for s in subdirs
                    if s not in ("AssetBundles", "resources", "reference", "Player data")
                ]
                if len(Path(directory).relative_to(folder).parts) >= 4:
                    subdirs.clear()
                for name in names:
                    if name == "content-manifest.json":
                        manifests.append(Path(directory) / name)
                    elif name.lower().startswith(
                        "guardian-tales-save-import-"
                    ) and name.lower().endswith(".zip"):
                        saves.append(Path(directory) / name)
            return manifests, saves

        def choose(found):
            manifests, saves = found

            def pick(candidates, pattern, title):
                if len(candidates) == 1:
                    return candidates[0]
                return filedialog.askopenfilename(
                    initialdir=folder, title=title, filetypes=[(title, pattern)]
                )

            manifest = None
            if manifests or not self.session.content.exists():
                manifest = pick(manifests, "content-manifest.json", "Select the content manifest")
                if not manifest:
                    return
            save = (
                None
                if self.session.state.exists()
                else pick(saves, "*.zip", "Select the save to import")
            )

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
            discover,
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
