# SPDX-License-Identifier: Apache-2.0
"""Install game content and transfer saves to and from the launcher profile."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing, nullcontext
from fnmatch import fnmatchcase
from pathlib import Path

from guardian_tales.content.content_pack import (
    bundle_version,
    import_pack,
    load_manifest,
    safe_name,
)
from guardian_tales.content.versions import installed_version, is_kr, manifest_version
from guardian_tales.launcher.packages import apk_files
from guardian_tales.runtime.service_control import active_services
from guardian_tales.runtime.state_lock import StateLock

ACCOUNT_DATABASE = "server.sqlite3"
ACCOUNT_CHECK = "Checking account integrity"


def discover_drive_files(folder):
    manifests, saves = [], []
    for directory, subdirs, names in os.walk(folder):
        subdirs[:] = [
            s for s in subdirs if s not in ("AssetBundles", "resources", "reference", "Player data")
        ]
        if len(Path(directory).relative_to(folder).parts) >= 4:
            subdirs.clear()
        for name in names:
            if name == "content-manifest.json":
                manifests.append(Path(directory) / name)
            elif name.lower().startswith("guardian-tales-save-import-") and name.lower().endswith(
                ".zip"
            ):
                saves.append(Path(directory) / name)
    return manifests, saves


def _preflight(manifest, stage, save, info=None):
    parent = stage.parent
    if info is None:
        info = load_manifest(manifest)
    missing = []
    for part in info["parts"]:
        name = safe_name(part["name"])
        if Path(name).name != name:
            raise ValueError("Invalid content ZIP part name.")
        path = manifest.parent / name
        if not path.is_file():
            missing.append(name)
        elif path.stat().st_size != part["bytes"]:
            raise ValueError(
                f"The size of {name} differs from the manifest. Download this part again."
            )
    if missing:
        detail = "Place these missing ZIP parts beside the manifest: " + ", ".join(missing)
        if any(manifest.parent.glob("drive-download-*.zip")):
            detail += ". Extract each drive-download ZIP and move the original part ZIPs beside the manifest."
        raise ValueError(detail)

    # Nested ZIPs remain on disk alongside their expanded resources. Count each output once.
    files = dict(info["payload"])
    files.update(("resources/files/" + name, record) for name, record in info["resources"].items())
    files.update(("reference/" + name, record) for name, record in info["references"].items())
    required = sum((r["bytes"] + 4095) // 4096 * 4096 for r in files.values())
    required += 2 * manifest.stat().st_size + 1024**2
    if save:
        with zipfile.ZipFile(save) as archive:
            required += sum(
                entry.file_size
                for entry in archive.infolist()
                if entry.filename == ACCOUNT_DATABASE
            )
    free = shutil.disk_usage(parent).free
    if free < required:
        raise ValueError(
            f"Not enough space in {parent}. Estimated need: {required / 1024**3:.2f} GiB; available: {free / 1024**3:.2f} GiB."
        )
    probe = stage / "content"
    try:
        probe.mkdir()
        (probe / "test").write_bytes(b"test")
        # Test the actual paths so machines with long-path support keep working.
        if os.name == "nt":
            longest = max(files, key=len)
            deepest = max(files, key=lambda name: len(name.rpartition("/")[0]))
            for name in {longest, deepest}:
                path = probe / name
                if len(str(path.resolve()).encode("utf-16-le")) >= 248 * 2:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
        with tempfile.TemporaryDirectory(dir=parent, prefix=".import-probe-") as temp:
            target = Path(temp)
            target.rmdir()
            probe.rename(target)
    except OSError as error:
        if getattr(error, "winerror", None) == 206:
            raise ValueError(
                f"The resource paths are too long for Windows at {parent}. Move the launcher to a shorter path and try again."
            ) from error
        raise ValueError(
            f"Cannot create and rename a test folder in {parent}. Choose a writable local folder for the launcher. {error}"
        ) from error


def _staging(destination):
    stage = destination.with_name("." + destination.name + "-import")
    if stage.resolve() != stage.parent.resolve() / stage.name:
        raise ValueError("The import staging directory points outside this profile.")
    return stage


def content_pending(destination):
    return (_staging(destination) / "verified").is_file()


def _check_destination(destination):
    if destination.resolve() != destination.parent.resolve() / destination.name:
        raise ValueError("The installed content directory points outside this profile.")
    if not content_status(destination):
        raise ValueError("Select an existing launcher game installation to change its files.")


def _check_sources(destination, *sources):
    current, stage = destination.resolve(), _staging(destination)
    for source in sources:
        path = Path(source).resolve()
        if path.is_relative_to(current) or path.is_relative_to(stage.resolve()):
            raise ValueError("Choose source game files outside the installed and staging folders.")


def _check_services(destination):
    database = destination.parent / "state/server.sqlite3"
    if any(
        active_services(kind, scope)
        for kind, scope in (("cdn", destination), ("game", database), ("inventory", database))
    ):
        raise ValueError("Stop the profile's running services before changing game files.")


# The panels also store mode settings beside the imported reference tables. Some
# refer to a complete prepared static body, valid only for the original game data.
_MODE_FILES = (
    "*.enabled",
    "guild_*_selection.json",
    "guild_*_static_*.bin",
    "kamazone_selection.json",
    "kamazone_practice.json",
    "kamazone_run.json",
    "kamazone_old_run_*.json",
    "kamazone_season_run_*.json",
    "kamazone_benefits_*.json",
    "orbital_enemy_level.json",
    "tower_floor_50_trial.json",
    "expedition_levels.json",
    "tetis_map_trial.json",
    "head-hunter-strings-*.key",
    "colosseum_practice.json",
    "lobby_notice.json",
    "lobby_notice_snapshots.json",
    "lobby_shop_sales.json",
)


def _mode_files(directory, managed=()):
    return [
        p
        for p in directory.iterdir()
        if p.name not in managed
        and p.is_file()
        and not p.is_symlink()
        and any(fnmatchcase(p.name, pattern) for pattern in _MODE_FILES)
    ]


def _preserve_mode_files(current, prepared):
    old, new = current / "reference", prepared / "reference"
    if old.resolve() != current.resolve() / "reference":
        raise ValueError("The current reference folder points outside this installation.")
    old_archive, archive = current / "mode-settings-backups", prepared / "mode-settings-backups"
    old_manifest = json.loads((current / "content-manifest.json").read_text(encoding="utf-8"))
    new_manifest = json.loads((prepared / "content-manifest.json").read_text(encoding="utf-8"))
    old_files = _mode_files(old, old_manifest["references"])
    managed = new_manifest["references"]
    # A failed switch can leave a partly copied overlay in the verified staging folder.
    for file in _mode_files(new, managed):
        file.unlink()
    if archive.exists():
        shutil.rmtree(archive)
    if not old_files and not old_archive.is_dir():
        return
    with (old / "static_data_get.bin").open("rb") as stream:
        old_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with (new / "static_data_get.bin").open("rb") as stream:
        new_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    sources = []
    if old_archive.is_dir() and old_archive.resolve() == current.resolve() / old_archive.name:
        for folder in old_archive.iterdir():
            if (
                re.fullmatch(r"[a-f0-9]{64}", folder.name)
                and folder.is_dir()
                and folder.resolve() == old_archive.resolve() / folder.name
            ):
                sources.append((folder.name, _mode_files(folder)))
    sources.append((old_digest, old_files))
    for digest, files in sources:
        for file in files:
            target = new if digest == new_digest and file.name not in managed else archive / digest
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target / file.name)


def _activate_content(destination, stage, replace):
    prepared, previous = stage / "content", stage / "previous-content"
    if prepared.exists():
        if not content_status(prepared):
            raise ValueError("The staged content report is missing.")
        if replace:
            # A process killed between the two renames leaves the old pack here.
            if previous.exists() and not destination.exists():
                previous.rename(destination)
            _check_destination(destination)
            if previous.exists():
                raise ValueError("The previous installation is still in the import folder.")
            _preserve_mode_files(destination, prepared)
            destination.rename(previous)
        elif destination.exists():
            raise ValueError(
                "There is already content at the destination. The staged pack was kept."
            )
        try:
            prepared.rename(destination)
        except OSError:
            if replace:
                previous.rename(destination)
            raise
    elif not content_status(destination):
        raise ValueError("The verified content directory is missing.")
    # Removing the old pack is safe only after the verified pack is in place.
    if replace and previous.exists():
        shutil.rmtree(previous)


def _finish_content(destination, stage, progress):
    if progress:
        progress("Finishing installation", 0, 0)
    job = json.loads((stage / "launcher-import.json").read_text(encoding="utf-8"))
    replace = job.get("replace", False)
    state = destination.parent / "state"
    if replace:
        _check_services(destination)
    try:
        with StateLock(state) if replace and state.is_dir() else nullcontext():
            _activate_content(destination, stage, replace)
    except OSError as error:
        raise OSError(
            f"The pack is verified, but installation could not finish at {destination}. Close anything using that folder, then choose Retry installation in Setup. {error}"
        ) from error
    try:
        if job["save"] and not replace and not state.exists():
            if progress:
                progress(ACCOUNT_CHECK, 0, 0)
            import_account(job["save"], state)
    finally:
        # A failed account import can be retried separately once content is installed.
        (stage / "verified").unlink()
        (stage / "launcher-import.json").unlink()
        stage.rmdir()


def selected_version(source, *, dump):
    """Read the selected build before choosing a profile. Installation rechecks it."""
    if dump:
        from guardian_tales.content.dump_import import game_directory

        return bundle_version(game_directory(source) / "assetbundle-version")
    return manifest_version(json.loads(Path(source).read_text(encoding="utf-8")))


def check_region(version, expected_kr):
    if expected_kr is not None and is_kr(version) != expected_kr:
        label = "KR" if is_kr(version) else "Global"
        raise ValueError(f"These {label} files do not match the destination profile.")


def retry_content(destination, *, progress=None, expected_kr=None):
    destination = Path(destination)
    with StateLock(destination.parent, filename=".content-import.lock"):
        if not content_pending(destination):
            raise ValueError("There is no verified installation to retry.")
        staged = _staging(destination) / "content"
        check_region(installed_version(staged if staged.exists() else destination), expected_kr)
        _finish_content(destination, _staging(destination), progress)


def _install(destination, prepare, *, progress=None, save=None, replace=False, expected_kr=None):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with StateLock(destination.parent, filename=".content-import.lock"):
        if content_pending(destination):
            raise ValueError("A verified pack is waiting. Choose Retry installation in Setup.")
        if replace:
            _check_destination(destination)
            _check_services(destination)
        elif destination.exists():
            raise ValueError("This profile already has content. Use Verify content to check it.")
        stage = _staging(destination)
        job = stage / "launcher-import.json"
        if stage.exists():
            if (stage / "previous-content").exists():
                raise ValueError(f"A previous installation is still in the import folder: {stage}")
            if job.is_file():
                shutil.rmtree(stage)
            else:
                # An interruption just after mkdir can leave an empty directory.
                try:
                    stage.rmdir()
                except OSError as error:
                    raise ValueError(f"The import folder is already in use: {stage}") from error
        if progress:
            progress("Checking installation inputs and destination", 0, 0)
        stage.mkdir()
        try:
            job.write_text(
                json.dumps(
                    {"save": str(Path(save).resolve()) if save else None, "replace": replace}
                ),
                encoding="utf-8",
            )
            result = prepare(stage)
            if expected_kr is not None:
                check_region(installed_version(stage / "content"), expected_kr)
            (stage / "verified").touch()
        except Exception:
            shutil.rmtree(stage)
            raise
        _finish_content(destination, stage, progress)
        return result


def install_content(
    manifest, destination, *, progress=None, save=None, replace=False, expected_kr=None
):
    manifest = Path(manifest)
    info = None
    if expected_kr is not None:
        info = load_manifest(manifest)
        check_region(manifest_version(info), expected_kr)
    if replace:
        if save is not None:
            raise ValueError("Change game files separately from importing an account.")
        info = info or load_manifest(manifest)
        parts = (manifest.parent / safe_name(part["name"]) for part in info["parts"])
        _check_sources(Path(destination), manifest, *parts)

    def prepare(stage):
        _preflight(manifest, stage, save, info)
        return import_pack(manifest, stage / "content", progress=progress)

    return _install(
        destination, prepare, progress=progress, save=save, replace=replace, expected_kr=expected_kr
    )


def install_dump(folder, apks, destination, *, progress=None, replace=False, expected_kr=None):
    from guardian_tales.content.dump_import import game_directory, prepare_dump

    if replace or expected_kr is not None:
        game_files = game_directory(folder)
        check_region(bundle_version(game_files / "assetbundle-version"), expected_kr)
        if replace:
            # Check both the selected parent and the resolved game files.
            _check_sources(Path(destination), folder, game_files, *apks)
        folder = game_files

    def prepare(stage):
        with apk_files(apks) as paths:
            return prepare_dump(folder, paths, stage / "content", progress=progress)

    return _install(
        destination, prepare, progress=progress, replace=replace, expected_kr=expected_kr
    )


def import_account(archive, destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError(
            "This profile already has a state directory. Your working save is retained."
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (
        zipfile.ZipFile(archive) as source,
        tempfile.TemporaryDirectory(dir=destination.parent) as temp,
    ):
        prepared = Path(temp) / "state"
        prepared.mkdir()
        entries = source.namelist()
        if ACCOUNT_DATABASE not in entries:
            raise ValueError("Choose the account ZIP containing server.sqlite3.")
        name = ACCOUNT_DATABASE
        checksum = name + ".sha256"
        if entries.count(name) != 1 or entries.count(checksum) != 1:
            raise ValueError(f"Missing checksum or repeated entry for {name}.")
        if source.getinfo(checksum).file_size > 512 or source.getinfo(name).file_size > 2**31:
            raise ValueError(f"Unexpected size for {name} or its checksum.")
        words = source.read(checksum).decode("ascii").split()
        if not words or not re.fullmatch(r"[a-fA-F0-9]{64}", words[0]):
            raise ValueError(f"Invalid checksum for {name}.")
        path = prepared / name
        with source.open(name) as incoming, path.open("xb") as target:
            shutil.copyfileobj(incoming, target)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != words[0].lower():
                raise ValueError(f"Checksum mismatch for {name}.")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError(f"Integrity check failed for {name}.")
            if not db.execute("SELECT 1 FROM imported_account WHERE id=1").fetchone():
                raise ValueError("No imported account found in the selected save.")
        prepared.rename(destination)


def export_account(state, archive):
    state, archive = Path(state).resolve(), Path(archive)
    if archive.suffix.lower() != ".zip":
        raise ValueError("Choose a .zip file for the exported save.")
    if not (state / ACCOUNT_DATABASE).is_file():
        raise ValueError("There is no local account to export.")

    with (
        tempfile.TemporaryDirectory() as work,
        tempfile.TemporaryDirectory(dir=archive.parent, prefix=".gt-save-") as staging,
    ):
        work = Path(work)
        pending = Path(staging) / "save.zip"
        with StateLock(state), zipfile.ZipFile(pending, "x", zipfile.ZIP_DEFLATED) as bundle:
            name = ACCOUNT_DATABASE
            source = state / name
            snapshot = work / name
            with (
                closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db,
                closing(sqlite3.connect(snapshot)) as backup,
            ):
                db.backup(backup)
            bundle.write(snapshot, name)
            with snapshot.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            bundle.writestr(name + ".sha256", f"{digest}  {name}\n")

        # Exercise the same restore path as a fresh launcher before replacing any previous backup.
        import_account(pending, work / "restored")
        pending.replace(archive)


def content_status(content):
    report = content / "import-report.json"
    if not report.is_file():
        return None
    data = json.loads(report.read_text(encoding="utf-8"))
    if data.get("result") != "PASS" or not all(
        (content / name).is_file()
        for name in ("manifest.json", "content-manifest.json", "reference/static_data_get.bin")
    ):
        raise ValueError("The installed pack is incomplete. Check your content files.")
    return data["content_id"]
