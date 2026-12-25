# SPDX-License-Identifier: Apache-2.0
"""Shared Tk window, Play and Setup controls for both desktop launchers."""

import sys
import tkinter as tk
from pathlib import Path
from tkinter import font, ttk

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
from guardian_tales.launcher.dialogs import InlineStatus, dark_title_bar

HOST = "Server only"


class LauncherView:
    """Build and refresh the controls using the launcher's platform callbacks."""

    def build_window(self):
        root = self.root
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

    def refresh_controls(self, *, content, pending, saved):
        verified = bool(content and not pending)
        self.save_state.set("Working copy ready" if saved else "Waiting for a save")
        running = bool(self.session.workers or self.session.game_device)
        if verified and self.installed(self.other_region):
            self.region_button.configure(
                text=self.region, state="disabled" if self.busy or running else "normal"
            )
            self.region_button.pack(side="left", padx=(0, 12))
        else:
            self.region_button.pack_forget()
        if running and saved:
            self.save_state.set("Stop the session to export your save")
        ready = verified and saved
        restore_needed = (
            self.selection()
            and not running
            and not self.busy
            and self.session.bridge_record().get("active")
        )
        if self.profile_ready is None or ready != self.profile_ready:
            self.tabs.select(self.play_page if ready else self.setup_page)
            self.profile_ready = ready
        self._refresh_summary(ready, running, verified, saved)
        self._refresh_status(ready, restore_needed)
        self._refresh_setup_actions(content, saved, running)
        self._refresh_play_actions(ready, verified, running, restore_needed)

    def _refresh_summary(self, ready, running, verified, saved):
        self.setup_heading.configure(
            text="Installation settings" if ready else "Set up your launcher"
        )
        setup_hint = "Select your game folder and APKs, then import your account ZIP."
        if running:
            setup_hint = "Stop the session to change your game files."
        elif verified:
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
            f"✓ {self.region} {self.client_version} verified" if verified else "Game files pending"
        )
        account = "✓ Account ready" if saved else "Account pending"
        self.files_ready.configure(text=files, fg=MINT if verified else MUTED)
        self.account_ready.configure(text=account, fg=MINT if saved else MUTED)
        for badge, complete in (
            (self.files_icon, verified),
            (self.account_icon, saved),
            (self.mumu_icon, self.cli.is_file()),
        ):
            badge.configure(style="Ready.Status.TLabel" if complete else "Busy.Status.TLabel")

    def _refresh_status(self, ready, restore_needed):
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

    def _refresh_setup_actions(self, content, saved, running):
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

    def _refresh_play_actions(self, ready, verified, running, restore_needed):
        self.selector["state"] = "disabled" if self.busy or running else "normal"
        self.start_button["text"] = "Play" if self.selection() else "Start local session"
        self.start_button["state"] = (
            "normal" if ready and not running and not self.busy else "disabled"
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
            if self.selection() and verified and not running and not self.busy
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
