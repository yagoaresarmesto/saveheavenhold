# SPDX-License-Identifier: Apache-2.0
"""Prepare a local content installation from a player's matching raw dump and APKs."""

import base64
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

from guardian_tales.content.static_tables import compress, decode, digest, records

from . import dump_codec, dump_maps
from .content_pack import (
    FORMAT,
    MAX_EXPANDED_BYTES,
    RESOURCE_PREFIXES,
    _progress,
    bundle_version,
    check,
    metadata,
    new_directory,
    resource_name,
)
from .versions import BUILDS, CLIENTS, client_identity, initial_zip, is_kr, package_name

ONDEMAND = "AssetBundles/Android/ondemand/"


def game_directory(selection):
    root = Path(selection).resolve(strict=True)
    candidates = {root, root / "files"}
    # Extracting a package-named archive can add an extra directory with the same name.
    for package in {package_name(version) for version in BUILDS}:
        candidates.add(root / package / package / "files")
    for pattern in ("game/*/files", "Android/data/*/files", "*/files", "data/*/files"):
        candidates.update(root.glob(pattern))
    found = [
        p for p in candidates if (p / "static_data").is_dir() and (p / "Android.index").is_file()
    ]
    if len(found) != 1:
        raise ValueError(
            "Choose one complete game dump, or its files folder containing Android.index and static_data."
        )
    source = found[0].resolve()
    if source.parent.name.startswith("com.kakaogames."):
        version = bundle_version(source / "assetbundle-version")
        if source.parent.name != package_name(version):
            raise ValueError("This regional dump does not match the game resource version.")
    return source


def inspect_apks(paths, *, expected_version=None):
    result, splits, base, native = [], set(), None, None
    for path in paths:
        path = Path(path).resolve(strict=True)
        with zipfile.ZipFile(path) as archive:
            entries = archive.namelist()
            if entries.count("AndroidManifest.xml") != 1:
                raise ValueError("An APK has a missing or repeated Android manifest")
            row = dump_codec.apk_manifest(archive.read("AndroidManifest.xml"))
            split = row.get("split", "")
            version = next(
                (
                    v
                    for v, build in CLIENTS.items()
                    if build.code == row.get("versionCode")
                    and build.distribution.package == row.get("package")
                ),
                None,
            )
            if version is None or row.get("versionName", version if split else None) != version:
                raise ValueError(
                    "Unsupported APK: select a supported Global or Korean base APK and its splits."
                )
            if expected_version is None:
                expected_version = version
            elif expected_version != version:
                raise ValueError(
                    f"Mismatched game files: expected {expected_version}, but {path.name} is {version}."
                )
            if split in splits:
                raise ValueError("Select one base APK and each matching split only once")
            splits.add(split)
            if not split:
                base = path
            if "lib/arm64-v8a/libil2cpp.so" in entries:
                if native is not None:
                    raise ValueError("Repeated ARM64 game library in the APK set")
                native = path
            result.append((split, path))
    if base is None or native is None:
        raise ValueError(
            "Select base.apk AND its ARM64 split, or a full ARM64 APK containing both."
        )
    return [p for _, p in sorted(result)], base, native


def _json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )


def _public_files(source):
    result = {}
    for prefix in RESOURCE_PREFIXES:
        directory = source / prefix
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            if not path.is_file() or path.name.endswith(".etag"):
                continue
            name = resource_name(path.relative_to(source).as_posix())
            if path.is_symlink() or not path.resolve().is_relative_to(source):
                raise ValueError("Game resources must stay inside the selected dump")
            result[name] = path
    for name in ("Android.index", "assetbundle-version", "patch-index"):
        path = source / name
        if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(source):
            result[name] = path
    return result


def _tables(files, reference, progress):
    tables, lines = {}, []
    selected = sorted(n for n in files if n.startswith("static_data/") and "/" not in n[12:])
    advance = _progress("Decoding startup tables", len(selected), progress)
    for name in selected:
        short = name[12:]
        revision, raw = dump_codec.decrypt(files[name].read_bytes())
        if short.startswith("strings-bin-"):
            if short == "strings-bin-enUS":
                (reference / short).write_bytes(raw)
        else:
            if short.endswith("-bin"):
                if not raw.startswith(b"k1ng"):
                    raise ValueError("Invalid binary static table: " + short)
                content = base64.b64encode(raw).decode("ascii")
            else:
                tables[short] = json.loads(raw)
                content = json.dumps(tables[short], ensure_ascii=False, separators=(",", ":"))
                raw = content.encode()
            lines.extend([short, content, str(revision), digest(raw)])
        advance()
    required = {
        "heroes",
        "items",
        "exps2",
        "constants",
        "chapterdata",
        "stages",
        "quests",
        "stagemetaitem",
    }
    if not required <= tables.keys() or not (reference / "strings-bin-enUS").is_file():
        raise ValueError("The dump is missing required startup tables or English localization")
    checksum = digest("\n".join(lines).encode())
    lines.extend(["__checksum__", checksum, "1", digest(checksum.encode())])
    body = compress(("\n".join(lines) + "\n").encode())
    records(decode(body))
    (reference / "static_data_get.bin").write_bytes(body)
    _json(
        reference / "static_data_check.bin",
        {"UpToDate": True, "Checksum": checksum, "QuitGameWhenStaticDataUpdateNeeded": False},
    )
    return tables


def _urls(tables, available):
    urls = set()

    def visit(value):
        if isinstance(value, str) and value.startswith("{") and "media/" in value:
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return
        if isinstance(value, dict):
            if any(isinstance(v, str) and v.startswith("media/") for v in value.values()):
                preserved = {
                    k: v for k, v in value.items() if isinstance(v, str) and v in available
                }
                if preserved:
                    urls.add(json.dumps(preserved, separators=(",", ":"), ensure_ascii=False))
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(tables)
    return sorted(urls)


def _maps(files, tables, ivs, reference, progress):
    names = {
        r["Tilemap"]["Default"]
        for r in tables["stages"]
        if isinstance(r.get("Tilemap"), dict) and r["Tilemap"].get("Default")
    }
    # Stages without maps (unused templates, timed future content) are retained
    # in the static tables but cannot supply a story interaction catalog.
    selected = sorted(n for n in names if "Tilemaps/" + n + ".bytes" in files)
    result, iv = {}, None
    advance = _progress("Preparing story interactions", len(selected), progress)
    for name in selected:
        data = files["Tilemaps/" + name + ".bytes"].read_bytes()
        if iv is None and not data.startswith(b"KONG"):
            for candidate in ivs:
                try:
                    raw = dump_codec.tilemap(data, name, candidate)
                except ValueError:
                    continue
                iv = candidate
                break
            else:
                raise ValueError("The APK does not match the dump's tilemap format")
        raw = dump_codec.tilemap(data, name, iv)
        result[name] = dump_maps.catalog(raw)
        advance()
    _json(
        reference / "story_handles.json", {"tilemaps": {k: v["handles"] for k, v in result.items()}}
    )
    _json(
        reference / "story_map_events.json",
        {"tilemaps": {k: v["events"] for k, v in result.items()}},
    )
    return len(result)


def _indexed_files(files):
    expected = {}
    for line in dump_codec.decrypt(files["Android.index"].read_bytes())[1].decode().splitlines():
        parts = line.split("\t")
        if (
            len(parts) != 4
            or not re.fullmatch(r"[0-9a-f]{40}", parts[1])
            or not parts[2].isdecimal()
        ):
            raise ValueError("Invalid Android resource index")
        name = resource_name(parts[0])
        if name in expected:
            raise ValueError("Duplicate Android resource index member")
        expected[name] = (parts[1], int(parts[2]))
    return expected


def prepare_dump(selection, apk_paths, output, *, progress=None):
    """Prepare into an empty staging directory; never edit the source or a save."""
    from .dump_catalogs import build_catalogs

    source = game_directory(selection)
    version = bundle_version(source / "assetbundle-version")
    paths, base, native = inspect_apks(apk_paths, expected_version=version)
    output = new_directory(output)
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("Install outside the selected source dump")
    files = _public_files(source)
    if is_kr(version):
        from .kr_dump import KoreanSnapshot

        snapshot = KoreanSnapshot(source, version)
        snapshot.add_supplements(files)
        expected = {}
    else:
        expected = _indexed_files(files)
    with zipfile.ZipFile(base) as archive:
        embedded = {
            m.filename[7:]: m
            for m in archive.infolist()
            if m.filename.startswith(tuple("assets/" + p for p in RESOURCE_PREFIXES))
            and not m.is_dir()
        }
        if len(embedded) != len([m for m in archive.infolist() if m.filename[7:] in embedded]):
            raise ValueError("Duplicate APK resource member")
        for name, entry in embedded.items():
            resource_name(name)
            if entry.file_size > MAX_EXPANDED_BYTES:
                raise ValueError("APK resource exceeds its size limit")
        total_bytes = sum(p.stat().st_size for p in files.values()) + sum(
            m.file_size for m in embedded.values()
        )
        needed = total_bytes * 2 + sum(p.stat().st_size for p in paths) + 256 * 1024**2
        if total_bytes > MAX_EXPANDED_BYTES or needed > shutil.disk_usage(output.parent).free:
            raise ValueError(
                f"Not enough installation space. Required estimate: {needed / 1024**3:.2f} GiB."
            )
        available = set(files) | set(embedded)
        if is_kr(version):
            snapshot.validate_resources(available)
        missing, alternatives = [], []
        for name in expected:
            if name in available:
                continue
            other = (
                name.replace(".h264.", ".h265.")
                if ".h264." in name
                else name.replace(".h265.", ".h264.")
            )
            if other != name and other in available:
                alternatives.append(name)
            elif name.startswith(ONDEMAND):
                missing.append(name)
            else:
                raise ValueError("Incomplete dump; missing required resource: " + name)
        resources, reference = output / "resources/files", output / "reference"
        resources.mkdir(parents=True)
        reference.mkdir()
        installed = {}
        advance = _progress("Copying game resources", len(available), progress)
        for name in sorted(available):
            target = resources / name
            target.parent.mkdir(parents=True, exist_ok=True)
            sha1 = hashlib.sha1()
            sha256 = hashlib.sha256()
            count = 0
            stream = files[name].open("rb") if name in files else archive.open(embedded[name])
            with stream, target.open("xb") as dest:
                while block := stream.read(1024 * 1024):
                    sha1.update(block)
                    sha256.update(block)
                    count += len(block)
                    dest.write(block)
            if name in expected and (sha1.hexdigest(), count) != expected[name]:
                raise ValueError(
                    "Resource differs from Android.index; dump matching files again: " + name
                )
            installed[name] = {"bytes": count, "sha256": sha256.hexdigest()}
            advance()
        if is_kr(version):
            snapshot.verify_install(installed)
            literals = []
        else:
            literals, ivs = _legacy_metadata(archive, native, progress)
    local_files = {n: resources / n for n in installed}
    if is_kr(version):
        tables = snapshot.prepare_tables(reference, progress)
    else:
        tables = _tables(local_files, reference, progress)
    (reference / "resource_urls.bin").write_bytes(
        compress(json.dumps(_urls(tables, installed), ensure_ascii=False).encode())
    )
    products = sorted({s for s in literals if re.fullmatch(r"aos_gdts_[a-zA-Z0-9_]+", s)})
    (reference / "product_ids.bin").write_bytes(
        compress(
            json.dumps(
                {"Consumables": products, "NonConsumables": [], "Subscriptions": []}
            ).encode()
        )
    )
    build_catalogs(tables, reference, version=version)
    if is_kr(version):
        maps = snapshot.story_maps(installed, reference)
    else:
        maps = _maps(local_files, tables, ivs, reference, progress)
    return _finish(output, installed, paths, version, maps, missing, alternatives, progress)


def _legacy_metadata(archive, native, progress):
    with zipfile.ZipFile(native) as lib_archive:
        native_info = lib_archive.getinfo("lib/arm64-v8a/libil2cpp.so")
        if native_info.file_size > 256 * 1024**2:
            raise ValueError("Unsupported APK library size")
        info = archive.getinfo("assets/bin/Data/Managed/Resources/mscorlib.dll-resources.dat")
        if info.file_size > dump_codec.MAX_DECODED:
            raise ValueError("Unsupported APK metadata size")
        if progress:
            progress("Reading matching APK metadata", 0, 0)
        literals, ivs = dump_codec.apk_metadata(archive.read(info), lib_archive.read(native_info))
    return literals, ivs


def _finish(output, installed, paths, version, maps, missing, alternatives, progress):
    resources, reference = output / "resources/files", output / "reference"
    groups = {}
    for name in installed:
        if name.startswith(ONDEMAND):
            relative = name[len(ONDEMAND) :]
            group, sep, _ = relative.partition("/")
            if sep:
                groups.setdefault(ONDEMAND + group + ".zip", []).append((name, relative))
    groups[initial_zip(version)] = [
        (n, n) for n in installed if not n.startswith((ONDEMAND, "media/", "static_data/"))
    ]
    advance = _progress("Building offline download archives", len(groups), progress)
    for name, members in groups.items():
        target = resources / name
        if target.exists():
            raise ValueError("Unexpected archive already present in the raw dump: " + name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_STORED) as archive:
            for path, member in sorted(members):
                archive.write(resources / path, member)
        installed[name] = metadata(target)
        advance()
    installers = {}
    (output / "installers").mkdir()
    for i, path in enumerate(paths):
        name = f"{i:03}.apk"
        shutil.copyfile(path, output / "installers" / name)
        installers[name] = metadata(output / "installers" / name)
    refs = {p.name: metadata(p) for p in reference.iterdir()}
    manifest = {
        "format": FORMAT,
        "content_id": f"{CLIENTS[version].distribution.channel}-{version}-device-dump",
        "client": client_identity(version),
        "parts": [],
        "expand": [],
        "payload": {
            **{"reference/" + n: v for n, v in refs.items()},
            **{"resources/files/" + n: v for n, v in installed.items()},
        },
        "references": refs,
        "resources": installed,
        "installers": installers,
    }
    _json(output / "content-manifest.json", manifest)
    _json(
        output / "manifest.json",
        {"files": [{"path": "resources/files/" + n, **v} for n, v in installed.items()]},
    )
    report = check(output, progress=progress)
    report.update(
        {
            "source": "device-dump",
            "story_maps": maps,
            "missing_optional_resources": missing,
            "video_alternatives": alternatives,
        }
    )
    _json(output / "import-report.json", report)
    return report
