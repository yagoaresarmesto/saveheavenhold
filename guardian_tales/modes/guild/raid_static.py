# SPDX-License-Identifier: Apache-2.0
"""Prepare local Raid calendar and boss data from immutable external tables."""

import hashlib
import json
import os
import tempfile
import time

# Keep the original module API for existing callers.
from guardian_tales.content.regions import service_for
from guardian_tales.content.static_cache import selected_static_seed as selected_static_seed
from guardian_tales.content.static_tables import MAX_STATIC as MAX_STATIC
from guardian_tales.content.static_tables import (
    compress,
    decode,
    digest,
    records,
)
from guardian_tales.content.static_tables import native_lz4 as native_lz4
from guardian_tales.content.static_tables import record_bytes as record_bytes
from guardian_tales.content.static_tables import source_tables as source_tables
from guardian_tales.core.atomic import atomic_replace
from guardian_tales.runtime.packet_reader import MAX_PACKET

from .raid_catalog import MANIFEST_KEYS, load_selection, validate_season
from .raid_catalog import validate_manifest as validate_manifest

LOCAL_FROM = "2000-01-01T00:00:00+00:00"
LOCAL_TO = "2099-12-24T23:59:59+00:00"
LOCAL_REWARD_UNTIL = "2099-12-31T23:59:59+00:00"


def prepare(
    references,
    season,
    previous_revision=0,
    *,
    lineup=None,
    rotation_tables=False,
    hp_per_bar=None,
    attacks=None,
):
    source = references.directory / "static_data_get.bin"
    if not source.is_file() or not 5 <= source.stat().st_size <= MAX_PACKET:
        raise ValueError("Raid activation requires the matching external static_data_get.bin")
    raw = decode(source.read_bytes())
    lines, items = records(raw)
    if not {"guildraid2", "seasondate", "__checksum__"} <= items.keys():
        raise ValueError("Missing raid, calendar or checksum static record")
    raid = json.loads(items["guildraid2"][1])
    if not isinstance(raid, dict) or any(
        not isinstance(raid.get(key), list) or any(not isinstance(row, dict) for row in raid[key])
        for key in ("Seasons", "Boss", "BossDetails")
    ):
        raise ValueError("Invalid preserved raid static table shape")
    matches = [s for s in raid.get("Seasons", []) if s.get("Id") == season["season_id"]]
    if len(matches) != 1 or any(
        matches[0].get(k) != season[v]
        for k, v in (("BossSet", "boss_set"), ("RoundSet", "round_set"))
    ):
        raise ValueError("Raid season does not match the preserved static tables")
    selected = matches[0]
    date_id = selected.get("SeasonDateId")
    if type(date_id) is not int or not 5400001 <= date_id <= 5400999:
        raise ValueError("Selected season must use the matching raid calendar range")
    if sum(s.get("SeasonDateId") == date_id for s in raid["Seasons"]) != 1:
        raise ValueError("Selected raid calendar must not be shared between seasons")
    boss_rows = [b for b in raid.get("Boss", []) if b.get("SetId") == season["boss_set"]]
    details = {b["Id"]: b for b in raid.get("BossDetails", [])}
    actual = sorted(
        (
            {"slot": b["Slot"], "id": b["Id"], "stage_id": details[b["Id"]]["StageId"]}
            for b in boss_rows
        ),
        key=lambda b: b["slot"],
    )
    if actual != sorted(season["bosses"], key=lambda b: b["slot"]):
        raise ValueError("Raid boss/stage catalog does not match preserved static tables")
    updates = {}
    if lineup is not None or rotation_tables:
        if "monsters" not in items:
            raise ValueError("Custom Raid rotations require the matching monster table")
        updates = {
            name: items[name][1]
            for name in ("guildraid2", "monsters", "monsters-bin", "stages")
            if name in items
        }
    if lineup is not None:
        from .raid_custom import (
            SANDY_CARRYOVER_MARKER,
            add_sandy_carryover_event,
            append_binary_monsters,
            build_season,
            set_hp_per_bar,
            use_local_presentation,
        )

        monsters = json.loads(updates["monsters"])
        monster_count = len(monsters)
        season = build_season(raid, monsters, season, selected, lineup, attacks=attacks)
        if hp_per_bar is not None:
            season = set_hp_per_bar(raid, season, selected, hp_per_bar)
        if (
            any(boss == "sandmonster" for boss, _ in lineup)
            and (references.directory / SANDY_CARRYOVER_MARKER).is_file()
        ):
            if "stages" not in updates:
                raise ValueError("Sandy carryover requires the matching stage table")
            stages = json.loads(updates["stages"])
            add_sandy_carryover_event(stages)
            updates["stages"] = json.dumps(stages, ensure_ascii=False, separators=(",", ":"))
        validate_season(season)
        use_local_presentation(raid, selected, references.directory)
        updates["guildraid2"] = json.dumps(raid, ensure_ascii=False, separators=(",", ":"))
        if len(monsters) != monster_count:
            updates["monsters"] = json.dumps(monsters, ensure_ascii=False, separators=(",", ":"))
            if "monsters-bin" in updates:
                updates["monsters-bin"] = append_binary_monsters(
                    updates["monsters-bin"], monsters[monster_count:]
                )
    calendar = json.loads(items["seasondate"][1])
    if (
        not isinstance(calendar, dict)
        or not isinstance(calendar.get("EventPeriod"), list)
        or any(not isinstance(row, dict) for row in calendar["EventPeriod"])
    ):
        raise ValueError("Invalid preserved season calendar table shape")
    dates = [d for d in calendar.get("EventPeriod", []) if d.get("Id") == date_id]
    if len(dates) != 1:
        raise ValueError("Selected raid needs one existing calendar row")
    date = dates[0]
    service = service_for(references)
    for key, value in (("From", LOCAL_FROM), ("To", LOCAL_TO), ("RewardUntil", LOCAL_REWARD_UNTIL)):
        if key == "RewardUntil" and key not in date:
            continue
        if not isinstance(date.get(key), dict) or service not in date[key]:
            raise ValueError("Selected raid date must contain explicit regional timestamps")
        date[key][service] = value
    content = json.dumps(calendar, ensure_ascii=False, separators=(",", ":"))
    updates["seasondate"] = content
    revision = max(int(time.time()), previous_revision + 1, 1 + max(items[k][2] for k in updates))
    if revision > 0x7FFFFFFF:
        raise ValueError("Local static revision exceeds the native integer range")
    base = items["__checksum__"][1].encode()
    checksum_input = b"local-raid-calendar-v1\n" + base + b"\n" + content.encode()
    if "guildraid2" in updates:
        checksum_input += b"\n" + b"\n".join(
            digest(record_bytes(name, value)).encode()
            for name, value in updates.items()
            if name != "seasondate"
        )
    checksum = digest(checksum_input)
    updates["__checksum__"] = checksum
    for name, value in updates.items():
        at = items[name][0]
        lines[at : at + 4] = [
            name + "\n",
            value + "\n",
            str(revision) + "\n",
            digest(record_bytes(name, value)) + "\n",
        ]
    prepared = "".join(lines).encode()
    body = compress(prepared)
    if decode(body) != prepared:
        raise ValueError("Prepared static body failed its compression round trip")
    sha256 = hashlib.sha256(body).hexdigest()
    path = references.directory / f"guild_raid_static_{sha256}.bin"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=references.directory, prefix=".raid-static-", delete=False
        ) as stream:
            temporary = stream.name
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        atomic_replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            os.unlink(temporary)
    manifest = {
        "static_data_sha256": sha256,
        "static_data_checksum": checksum,
        "static_data_revision": revision,
    }
    if "guildraid2" in updates:
        manifest["rotation_tables"] = True
    if lineup is not None:
        manifest["custom_season"] = season
        if attacks and any(attacks):
            manifest["custom_attacks"] = attacks
    return manifest


def bootstrap_override(references, filename, request):
    if filename not in ("static_data_get.bin", "static_data_check.bin"):
        return None

    selection = load_selection(references)
    if selection is None or not MANIFEST_KEYS <= selection.keys():
        return None
    if filename == "static_data_check.bin":
        current = request.get("Checksum") if isinstance(request, dict) else None
        return json.dumps(
            {
                "UpToDate": current == selection["static_data_checksum"],
                "Checksum": selection["static_data_checksum"],
                "QuitGameWhenStaticDataUpdateNeeded": False,
            }
        ).encode()
    path = references.directory / f"guild_raid_static_{selection['static_data_sha256']}.bin"
    if not path.is_file() or not 5 <= path.stat().st_size <= MAX_PACKET:
        raise ValueError("Prepared raid static body is missing; run raid-season set again")
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != selection["static_data_sha256"]:
        raise ValueError("Prepared raid static body checksum mismatch")
    return body
