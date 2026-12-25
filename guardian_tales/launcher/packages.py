# SPDX-License-Identifier: Apache-2.0
"""Select, unpack and verify the APKs used by launcher setup and installation."""

import json
import shutil
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath


@contextmanager
def apk_files(selection):
    """Provide one installable set for ADB for the duration of the install."""
    suffixes = [Path(path).suffix.lower() for path in selection]
    if suffixes and all(suffix == ".apk" for suffix in suffixes):
        yield selection
        return
    if suffixes != [".apks"]:
        raise ValueError("Choose one .apks archive, or the base .apk and its splits together.")

    with tempfile.TemporaryDirectory(prefix="gt-launcher-apks-") as directory:
        paths = []
        try:
            with zipfile.ZipFile(selection[0]) as archive:
                members = [
                    member
                    for member in archive.infolist()
                    if not member.is_dir() and member.filename.lower().endswith(".apk")
                ]
                if not members:
                    raise ValueError("This .apks archive contains no APK files.")
                names = [PurePosixPath(member.filename.lower()) for member in members]
                if len(members) > 1 and (
                    len({name.parent for name in names}) != 1
                    or len(set(names)) != len(names)
                    or not any(name.name == "base.apk" for name in names)
                ):
                    raise ValueError(
                        "Choose a single set containing base.apk and its matching splits."
                    )
                if sum(member.file_size for member in members) > shutil.disk_usage(directory).free:
                    raise ValueError(
                        "There is not enough temporary disk space to open this .apks archive."
                    )
                members.sort(
                    key=lambda member: PurePosixPath(member.filename.lower()).name != "base.apk"
                )
                for index, member in enumerate(members):
                    # The APK manifest identifies the split. Archive paths are never used as output paths.
                    path = Path(directory) / f"{index}.apk"
                    with archive.open(member) as source, path.open("xb") as target:
                        shutil.copyfileobj(source, target, length=1024 * 1024)
                    paths.append(str(path))
        except zipfile.BadZipFile as error:
            raise ValueError("The .apks archive is damaged or incomplete.") from error
        yield paths


def apk_install_error(output):
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in output or "INCONSISTENT_CERTIFICATES" in output:
        return ValueError(
            "Android rejected the APK signature. Use APKs signed by the same publisher "
            "or choose an empty dedicated MuMu instance."
        )
    if "INSTALL_FAILED_INSUFFICIENT_STORAGE" in output:
        return ValueError(
            "Android has insufficient storage. Free space in this MuMu instance and retry."
        )
    return ValueError("Android could not install this APK set: " + output.strip()[-300:])


def imported_apks(content):
    """Use only the APKs copied and verified during this profile's dump import."""
    from guardian_tales.content.content_pack import metadata
    from guardian_tales.content.dump_import import inspect_apks

    content = Path(content).resolve()
    manifest = json.loads((content / "content-manifest.json").read_text(encoding="utf-8"))
    paths = []
    for name, expected in manifest.get("installers", {}).items():
        path = content / "installers" / name
        if (
            Path(name).name != name
            or not name.endswith(".apk")
            or not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(content)
            or metadata(path) != expected
        ):
            raise ValueError("An imported APK is missing or changed. Verify content in Setup.")
        paths.append(str(path))
    if paths:
        inspect_apks(paths, expected_version=manifest["client"]["version"])
    return paths
