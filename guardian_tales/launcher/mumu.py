# SPDX-License-Identifier: Apache-2.0
"""Windows MuMu device and APK operations, plus shared Android build and launch checks."""

import json
import os
import re
import subprocess
from pathlib import Path

from guardian_tales.content.versions import BUILDS, DEFAULT_VERSION, is_kr, package_name
from guardian_tales.launcher.packages import apk_files, apk_install_error
from guardian_tales.launcher.startup import SessionIssue, hidden_console, startup_step
from guardian_tales.runtime.android_bridge import Device, matches_game_build, serial


class GameUpdateRequired(SessionIssue):
    """The selected APKs can update the installed Global game in place."""

    def __init__(self, installed_version, version):
        self.installed_version = installed_version
        self.version = version
        super().__init__(
            f"This instance has Guardian Tales {installed_version}. "
            f"The selected game files require {version} (build {BUILDS[version]}).",
            "Update game",
        )


def find_mumu_cli(preferred=None):
    root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Netease"
    candidates = [Path(preferred)] if preferred else []
    for folder in ("MuMuPlayerGlobal-12.0", "MuMuPlayer"):
        candidates.append(root / folder / "nx_main" / "mumu-cli.exe")
    return next((path for path in candidates if path.is_file()), candidates[0])


def instances(cli):
    if not Path(cli).is_file():
        return []
    raw = subprocess.check_output([cli, "info", "--vmindex", "all"], timeout=10, **hidden_console())
    result = json.loads(raw)
    rows = [result] if "index" in result else result.values()
    return [
        (int(row["index"]), row["name"], row.get("is_android_started"))
        for row in rows
        if isinstance(row, dict)
        and str(row.get("index", "")).isdigit()
        and int(row["index"]) > 0
        and not row.get("is_main")
        and row.get("name")
    ]


def connect_device(cli, target):
    device = Device(cli, *target)
    info = device.check()
    if not info.get("is_android_started"):
        raise SessionIssue(
            f"{target[1]} is offline. Start it in MuMu, then refresh the list.", "Refresh MuMu"
        )
    address = serial(info)
    subprocess.run(
        [device.adb_path, "connect", address],
        check=True,
        capture_output=True,
        timeout=15,
        **hidden_console(),
    )
    return device


def check_build(device, version=DEFAULT_VERSION):
    package = device.adb("shell", "dumpsys", "package", package_name(version)).decode(
        errors="replace"
    )
    check_package_build(package, version)


def check_package_build(package, version):
    if "versionCode=" not in package:
        raise SessionIssue(
            "Guardian Tales is missing. Install the game in this instance.", "Install APK files"
        )
    if matches_game_build(package, version):
        return
    for installed, code in BUILDS.items():
        if (
            package_name(installed) == package_name(version)
            and code < BUILDS[version]
            and matches_game_build(package, installed)
        ):
            raise GameUpdateRequired(installed, version)
    edition = "Korean" if is_kr(version) else "Global"
    raise SessionIssue(
        f"The selected game files require {edition} Google Play {version} (build {BUILDS[version]}). Select a dedicated instance with that build.",
        "Refresh MuMu",
    )


def install_apks(cli, target, files, *, version=DEFAULT_VERSION, allow_update=False):
    from guardian_tales.content.dump_import import inspect_apks

    device = connect_device(cli, target)
    flags = []
    app = package_name(version)
    if device.adb("shell", "pm", "path", app, check=False).startswith(b"package:"):
        try:
            check_build(device, version)
        except GameUpdateRequired:
            if not allow_update:
                raise
            flags.append("-r")
        else:
            return "The supported game is already installed."
    with apk_files(files) as packages:
        inspect_apks(packages, expected_version=version)
        action = "install-multiple" if len(packages) > 1 else "install"
        try:
            output = device.adb(action, *flags, "--pkg", app, *packages).decode(errors="replace")
        except subprocess.TimeoutExpired as error:
            raise ValueError(
                "Android is taking longer than expected. Wait a moment, then try Play again."
            ) from error
        except RuntimeError as error:
            raise apk_install_error(str(error)) from error
        if "Success" not in output.splitlines():
            raise apk_install_error(output)
    try:
        check_build(device, version)
    except SessionIssue as error:
        raise ValueError(
            f"Android reported success, but the launcher could not verify Guardian Tales {version}. Check the installed version in MuMu."
        ) from error
    return "Game updated and verified." if flags else "Game installed and verified."


def open_game_activity(name, adb, version=DEFAULT_VERSION):
    app = package_name(version)
    with startup_step(
        f"The session is ready, but Android could not open Guardian Tales on {name}.",
        "Retry opening game",
    ):
        intent = ("-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
        output = adb("shell", "cmd", "package", "resolve-activity", "--brief", *intent, "-p", app)
        component = next(
            (
                line
                for line in output.decode().splitlines()
                if re.fullmatch(re.escape(app) + r"/[\w.$]+", line)
            ),
            None,
        )
        if not component:
            raise ValueError("Android could not find the game's launcher activity.")
        response = adb("shell", "am", "start", "-W", *intent, "-n", component).decode(
            errors="replace"
        )
        if "Status: ok" not in response.splitlines():
            raise ValueError(response.strip() or "Android did not confirm the launch.")
