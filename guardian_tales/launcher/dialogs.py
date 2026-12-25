# SPDX-License-Identifier: Apache-2.0
"""Launcher feedback, file selection and release preview dialogs."""

import sys
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, ttk

from guardian_tales.content.versions import KOREA
from guardian_tales.launcher.appearance import (
    BG,
    CARD,
    EDGE,
    FEATURE,
    FG,
    FONT,
    HEADER,
    MINT,
    MUTED,
)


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


def choose_drive_files(folder, found, session):
    manifests, saves = found

    def pick(candidates, pattern, title):
        if len(candidates) == 1:
            return candidates[0]
        return filedialog.askopenfilename(
            initialdir=folder, title=title, filetypes=[(title, pattern)]
        )

    manifest = None
    if manifests or not session.content.exists():
        manifest = pick(manifests, "content-manifest.json", "Select the content manifest")
        if not manifest:
            return None, None
    save = None if session.state.exists() else pick(saves, "*.zip", "Select the save to import")

    return manifest, save


def choose_dump():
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
        return folder, paths


def choose_export(root):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
    return filedialog.asksaveasfilename(
        parent=root,
        title="Export your local save",
        initialdir=Path.home(),
        initialfile=f"guardian-tales-save-import-{stamp}.zip",
        defaultextension=".zip",
        filetypes=[("Save archive", "*.zip")],
    )
