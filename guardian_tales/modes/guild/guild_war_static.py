# SPDX-License-Identifier: Apache-2.0
"""Reversible Guild War calendar overlay above the selected Raid and arena data."""

import hashlib
import json
import stat
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from guardian_tales.content.static_tables import decode, records
from guardian_tales.core.atomic import atomic_write
from guardian_tales.runtime.packet_reader import MAX_PACKET
from guardian_tales.runtime.state_lock import StateLock

from . import guild_war_overlay as overlay
from . import guild_war_stages as stages
from .guild_war_overlay import END_INACTIVE as END_INACTIVE
from .guild_war_overlay import FEATURE_ID as FEATURE_ID
from .guild_war_overlay import OVERLAY_POLICY, ROUND_MODES
from .guild_war_overlay import START_INACTIVE as START_INACTIVE
from .punchking_static import bootstrap_override as arena_override
from .raid_static import MANIFEST_KEYS, validate_manifest
from .raid_static import bootstrap_override as raid_override

SELECTION = "guild_war_selection.json"
PHASES = {"coop-offense": 1, "coop-defense": 2, "multi-offense": 3, "multi-defense": 4}


def utc_now():
    return datetime.now(timezone.utc)


def base_body(references):
    body = arena_override(references, "static_data_get.bin", None)
    if body is None:
        body = raid_override(references, "static_data_get.bin", None)
    return references.read_bytes("static_data_get.bin") if body is None else body


def load_selection(references):
    path = references.directory / SELECTION
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("Invalid Guild War selection file")
        with path.open("rb") as stream:
            raw = stream.read(4097)
    except FileNotFoundError:
        return None
    if len(raw) > 4096:
        raise ValueError("Invalid Guild War selection file")
    value = json.loads(raw)
    if (
        not isinstance(value, dict)
        or set(value)
        - {
            "skip_basic",
            "basic_course",
            "overlay_policy",
            "phase",
            "defend_castle",
            "attack_castle",
            "round_mode",
        }
        != {"client", "season_id", "period", "base_sha256"} | MANIFEST_KEYS
        or "overlay_policy" in value
        and (
            type(value["overlay_policy"]) is not int
            or value["overlay_policy"] not in (3, 4, 5, 6, OVERLAY_POLICY)
        )
        or type(value.get("skip_basic", False)) is not bool
        or type(value.get("basic_course", False)) is not bool
        or type(value.get("phase", 1)) is not int
        or value.get("phase", 1) not in PHASES.values()
        or type(value.get("defend_castle", 0)) is not int
        or not 0 <= value.get("defend_castle", 0) <= 0x7FFFFFFF
        or value.get("defend_castle", 0) > 0
        and value.get("phase", 1) != 4
        or type(value.get("attack_castle", 0)) is not int
        or not 0 <= value.get("attack_castle", 0) <= 0x7FFFFFFF
        or value.get("attack_castle", 0) > 0
        and value.get("phase", 1) != 3
        or type(value.get("round_mode", "auto")) is not str
        or value.get("round_mode", "auto") not in ROUND_MODES
        or value.get("round_mode", "auto") != "auto"
        and value.get("phase", 1) not in (3, 4)
        or value["client"] != references.client
        or type(value["season_id"]) is not int
        or value["season_id"] != 1
        or not isinstance(value["base_sha256"], str)
        or len(value["base_sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in value["base_sha256"])
        or not isinstance(value["period"], dict)
        or set(value["period"]) != {"from", "to"}
    ):
        raise ValueError("Invalid Guild War selection")
    try:
        start, end = (datetime.fromisoformat(value["period"][key]) for key in ("from", "to"))
        if (
            start.utcoffset() != timedelta(0)
            or end.utcoffset() != timedelta(0)
            or end - start != timedelta(days=7)
        ):
            raise ValueError("Guild War requires a seven-day UTC period")
    except (TypeError, ValueError) as error:
        raise ValueError("Invalid Guild War period") from error
    validate_manifest(value)
    return value


class WarSelectionChanged(ValueError):
    """A client tried to publish over a different Guild War configuration."""


def selection_revision(selection):
    if selection is None:
        return "disabled"
    # Phase and castle choices can differ even with identical prepared tables.
    return hashlib.sha256(json.dumps(selection, sort_keys=True).encode()).hexdigest()


def check_revision(selection, expected_revision):
    if expected_revision is not None and selection_revision(selection) != expected_revision:
        raise WarSelectionChanged("Guild Wars settings changed. Reload before applying.")


@contextmanager
def war_lock(references, *, wait=False):
    # Preparing the parent can itself acquire the independent Raid/DKA lock.
    lock = StateLock(references.directory, filename=".guild_war.lock")
    deadline = time.monotonic() + 8 if wait else 0
    while True:
        try:
            lock.acquire()
            break
        except RuntimeError as error:
            if time.monotonic() >= deadline:
                raise WarSelectionChanged(
                    "Guild Wars is being updated. Reload and retry."
                ) from error
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.release()


def disable(references, *, expected_revision=None):
    if not references.directory.exists():
        check_revision(None, expected_revision)
        return
    with war_lock(references):
        if expected_revision is not None:
            check_revision(load_selection(references), expected_revision)
        (references.directory / SELECTION).unlink(missing_ok=True)


def enable(
    references,
    source=None,
    skip_basic=None,
    phase=None,
    defend_castle=None,
    attack_castle=None,
    round_mode=None,
    *,
    expected_revision=None,
    basic_course=None,
):
    if any(v is not None and type(v) is not bool for v in (skip_basic, basic_course)):
        raise ValueError("Guild War skip-basic policy must be Boolean")
    with war_lock(references):
        previous = load_selection(references)
        check_revision(previous, expected_revision)
        source = base_body(references) if source is None else source
        return _publish(
            references,
            source,
            previous,
            phase=phase,
            defend_castle=defend_castle,
            attack_castle=attack_castle,
            round_mode=round_mode,
            basic_course=basic_course,
        )


def _resolve_options(source, previous, phase, defend_castle, attack_castle, round_mode):
    """Carry forward choices only when they apply to the requested phase."""
    phase = (previous or {}).get("phase", 1) if phase is None else phase
    if type(phase) is not int or phase not in PHASES.values():
        raise ValueError("Select a native Guild War phase from 1 to 4")
    if defend_castle is None:
        defend_castle = (previous or {}).get("defend_castle", 0) if phase == 4 else 0
    if (
        type(defend_castle) is not int
        or not 0 <= defend_castle <= 0x7FFFFFFF
        or defend_castle > 0
        and phase != 4
    ):
        raise ValueError(
            "A local defense castle requires phase multi-defense and a native castle ID"
        )
    if defend_castle and defend_castle not in {row[0] for row in stages.castle_rows(source, 1)}:
        raise ValueError("Select a defense castle from the enabled native deployment")
    if attack_castle is None:
        attack_castle = (previous or {}).get("attack_castle", 0) if phase == 3 else 0
    if (
        type(attack_castle) is not int
        or not 0 <= attack_castle <= 0x7FFFFFFF
        or attack_castle > 0
        and phase != 3
    ):
        raise ValueError("A local siege target requires phase multi-offense and a native castle ID")
    if attack_castle and attack_castle not in {row[0] for row in stages.castle_rows(source, 1)}:
        raise ValueError("Select a siege target from the enabled native deployment")
    if round_mode is None:
        round_mode = (previous or {}).get("round_mode", "auto") if phase in (3, 4) else "auto"
    if (
        type(round_mode) is not str
        or round_mode not in ROUND_MODES
        or round_mode != "auto"
        and phase not in (3, 4)
    ):
        raise ValueError("Select auto round timing, or prep/combat for a native Multi phase")
    return phase, defend_castle, attack_castle, round_mode


def _publish(
    references,
    source,
    previous,
    *,
    phase=None,
    defend_castle=None,
    attack_castle=None,
    round_mode=None,
    basic_course=None,
):
    lines, items = records(decode(source))
    if (
        not {"guildwar", "guildraid2", "seasondate", "unlockfeature", "__checksum__"}
        <= items.keys()
    ):
        raise ValueError("Guild War needs matching war, raid and calendar static tables")
    war, raid, calendar = (
        json.loads(items[key][1]) for key in ("guildwar", "guildraid2", "seasondate")
    )
    dates, raid_ids, war_id = overlay.calendar_targets(war, raid, calendar)
    phase, defend_castle, attack_castle, round_mode = _resolve_options(
        source, previous, phase, defend_castle, attack_castle, round_mode
    )
    basic_course = overlay.prepare_war(war, previous, round_mode, basic_course)
    period, target_service = overlay.apply_calendar(
        references, previous, utc_now(), dates, raid_ids, war_id
    )
    features = overlay.unlock_features(items, target_service)
    body, checksum, revision = overlay.encode_overlay(
        lines, items, war, calendar, features, previous
    )
    sha256 = hashlib.sha256(body).hexdigest()
    value = {
        "client": references.client,
        "season_id": 1,
        "period": period,
        "base_sha256": hashlib.sha256(source).hexdigest(),
        "skip_basic": not basic_course,
        "basic_course": basic_course,
        "phase": phase,
        "defend_castle": defend_castle,
        "attack_castle": attack_castle,
        "round_mode": round_mode,
        "overlay_policy": OVERLAY_POLICY,
        "static_data_sha256": sha256,
        "static_data_checksum": checksum,
        "static_data_revision": revision,
    }
    atomic_write(references.directory / f"guild_war_static_{sha256}.bin", body)
    atomic_write(
        references.directory / SELECTION, json.dumps(value, separators=(",", ":")).encode()
    )
    return value


def prepared_body(references, selection):
    path = references.directory / f"guild_war_static_{selection['static_data_sha256']}.bin"
    if not path.is_file() or not 5 <= path.stat().st_size <= MAX_PACKET:
        raise ValueError("Prepared Guild War data is missing; run guild-war enable again")
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != selection["static_data_sha256"]:
        raise ValueError("Prepared Guild War data has the wrong digest")
    return body


def cooperative_stage_ids(references, selection):
    # Verify the current file before reusing an immutable, content-keyed catalog.
    return set(
        stages.cooperative_stage_ids(prepared_body(references, selection), selection["season_id"])
    )


def castle_specs(references, selection):
    """Read only the enabled season's native castle deployment catalog."""
    return deployment_castles(prepared_body(references, selection), selection["season_id"])


def deployment_castles(body, season_id):
    rows = stages.castle_rows(body, season_id)
    return {
        value: {"Id": value, "GroupId": group, "Grade": grade, "SpotId": spot}
        for value, group, grade, spot in rows
    }


def defense_stage_ids(references, selection):
    if selection.get("phase", 1) != 4 or not selection.get("defend_castle", 0):
        raise ValueError("Select a local defense castle in multi-defense first")
    return stages.defense_stage_ids(
        prepared_body(references, selection), selection["season_id"], selection["defend_castle"]
    )


def offense_stage_ids(references, selection):
    if selection.get("phase", 1) != 3:
        raise ValueError("Select multi-offense before entering a Fortress siege stage")
    return stages.offense_stage_ids(
        prepared_body(references, selection),
        selection["season_id"],
        selection.get("attack_castle", 0),
    )


def needs_refresh(selection, source):
    start, end = (datetime.fromisoformat(selection["period"][key]) for key in ("from", "to"))
    return (
        selection.get("overlay_policy") != OVERLAY_POLICY
        or not (selection.get("skip_basic") or selection.get("basic_course"))
        or selection["base_sha256"] != hashlib.sha256(source).hexdigest()
        or not start <= utc_now() < end
    )


def bootstrap_override(references, filename, request):
    if filename not in ("static_data_get.bin", "static_data_check.bin"):
        return None
    selection = load_selection(references)
    if selection is None:
        return None
    source = base_body(references)
    if needs_refresh(selection, source):
        with war_lock(references, wait=True):
            selection = load_selection(references)
            if selection is None:
                return None
            source = base_body(references)
            if needs_refresh(selection, source):
                selection = _publish(references, source, selection)
    if filename == "static_data_check.bin":
        current = request.get("Checksum") if isinstance(request, dict) else None
        return json.dumps(
            {
                "UpToDate": current == selection["static_data_checksum"],
                "Checksum": selection["static_data_checksum"],
                "QuitGameWhenStaticDataUpdateNeeded": False,
            }
        ).encode()
    return prepared_body(references, selection)
