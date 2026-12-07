# SPDX-License-Identifier: Apache-2.0
"""Update the installed macOS app bundle in place. Player data lives outside it."""

import ctypes
import os
import plistlib
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from guardian_tales.launcher import updates

APP_NAME = "Guardian Tales - Local Launcher.app"
IDENTIFIER = "org.saveheavenhold.launcher.mac-preview"
EXECUTABLE = Path("Contents/MacOS/GuardianTalesLauncher")


def bundle_info(app):
    with (app / "Contents/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if (
        info.get("CFBundleIdentifier") != IDENTIFIER
        or info.get("CFBundleExecutable") != EXECUTABLE.name
    ):
        raise ValueError("This app is not the Guardian Tales macOS launcher.")
    return info


def installed_label(app):
    info = bundle_info(app)
    version = info["CFBundleShortVersionString"]
    build = info.get("GTReleaseBuild", 0)
    suffix = f" (build {build})" if build else ""
    return f"macOS {version}{suffix} · Apple Silicon"


def is_newer(app, release):
    info = bundle_info(app)

    def version(value):
        parts = [int(n) for n in value.split(".")]
        return tuple((parts + [0])[:3])

    return (version(release.version), release.build) > (
        version(info["CFBundleShortVersionString"]),
        # First public 1.0 (build 3) predates the updater and its build stamp.
        max(info.get("GTReleaseBuild", 0), 3),
    )


def unpack(archive, destination):
    with zipfile.ZipFile(archive) as source:
        if sum(item.file_size for item in source.infolist()) > 3 * updates.LIMIT:
            raise ValueError("The expanded update is too large.")
        for item in source.infolist():
            parts = item.filename.removesuffix("/").split("/")
            if parts[0] not in (APP_NAME, "__MACOSX") or any(p in ("", ".", "..") for p in parts):
                raise ValueError("Unexpected path in the macOS update.")
            if stat.S_ISLNK(item.external_attr >> 16):
                # The bundled Python runtime uses relative links to sibling files.
                if item.file_size > 255:
                    raise ValueError("Unexpected symbolic link in the macOS update.")
                target = source.read(item).decode()
                if target in ("", ".", "..") or PurePosixPath(target).name != target:
                    raise ValueError("Unexpected symbolic link in the macOS update.")
    subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, destination], check=True)


def exchange(first, second):
    # Darwin renamex_np(RENAME_SWAP) exchanges both directories in one filesystem operation.
    swap = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).renamex_np
    swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    if swap(os.fsencode(first), os.fsencode(second), 2) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(first))


def install(app, release, report):
    app = app.resolve()
    if not is_newer(app, release):
        raise ValueError("This version is already installed or newer.")
    if "AppTranslocation" in app.parts or not os.access(app.parent, os.W_OK):
        raise ValueError("Move the app to a writable Applications folder, reopen it and try again.")
    original = app.stat()
    with tempfile.TemporaryDirectory(
        dir=app.parent, prefix=".gt-launcher-update-", ignore_cleanup_errors=True
    ) as temp:
        staging = Path(temp)
        archive = staging / "release.zip"
        updates.download(release, archive, report)
        report("Checking the downloaded macOS launcher…")
        unpack(archive, staging)
        new_app = staging / APP_NAME
        info = bundle_info(new_app)
        if (info["CFBundleShortVersionString"], info.get("GTReleaseBuild")) != (
            release.version,
            release.build,
        ):
            raise ValueError("The package does not match the published macOS release.")
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", new_app], check=True)
        resources = new_app / "Contents/Resources"
        subprocess.run(
            [
                resources / "runtime/bin/python3.11",
                "-I",
                "-B",
                "-c",
                "import sys; sys.path.insert(0,sys.argv[1]); import preview; preview.tk.Tcl()",
                str(resources),
            ],
            check=True,
            timeout=30,
        )
        if not os.path.samestat(app.stat(), original):
            raise ValueError("The installed app changed. Reopen it before updating.")
        exchange(app, new_app)
