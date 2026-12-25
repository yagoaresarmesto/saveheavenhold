# SPDX-License-Identifier: Apache-2.0
"""Kama-ZONE run initialization, local file loading and schema validation."""

import hashlib

from guardian_tales.core.validation import integer

from . import (
    kamazone,
    kamazone_aids,
    kamazone_battle,
    kamazone_events,
    kamazone_shelter,
    kamazone_shop,
)

STATE = "kamazone_run.json"


def initial_run(source, season_id, user_id, data):
    return dict(
        version=1,
        source_sha256=hashlib.sha256(source).hexdigest(),
        season_id=season_id,
        user_id=user_id,
        floor=1,
        difficulty=min(data["tiers"]),
        seed=0,
        active=False,
        stage_started=False,
        battle_started=False,
        current_node_id=data["starting"],
        characters=[],
        formation=None,
        states={},
        keeping_artifact_id=None,
        opening_aids={},
        infinite=False,
        clear_records={},
        season_points=0,
        preset_members=[],
        seen_operations=[],
        shops={},
        **kamazone_battle.defaults(),
        **kamazone_shelter.defaults(),
        **kamazone_events.defaults(),
    )


def valid_positions(value):
    return (
        isinstance(value, list)
        and len(value) == 4
        and all(integer(i, maximum=24) for i in value)
        and len(set(value)) == 4
    )


def valid_formation(value):
    return (
        isinstance(value, dict)
        and set(value) == {"Id", "Positions"}
        and integer(value["Id"])
        and valid_positions(value["Positions"])
    )


def run_file(source, season_id):
    return (
        f"kamazone_old_run_{season_id}.json" if season_id in kamazone.old_seasons(source) else STATE
    )


def load(references, filename=STATE):
    path = references.directory / filename
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 32768:
        raise ValueError("Invalid local Kama-ZONE run file")
    value = kamazone_events.upgrade(
        kamazone_shelter.upgrade(kamazone_battle.upgrade(references.json(filename)))
    )
    # Existing v1 files predate the distinction between opening the encounter
    # panel and loading combat. Reading them must not rewrite their contents.
    if isinstance(value, dict) and "battle_started" not in value:
        value = dict(value, battle_started=False)
    if isinstance(value, dict):
        value.setdefault("floor", 1)
        value.setdefault("keeping_artifact_id", None)
        value.setdefault("opening_aids", {})
        value.setdefault("infinite", False)
        value.setdefault("clear_records", {})
        value.setdefault("season_points", 0)
        value.setdefault("preset_members", [])
    if isinstance(value, dict) and "shops" not in value:
        value = dict(value, shops={})
    if (
        not isinstance(value, dict)
        or set(value)
        != {
            "version",
            "source_sha256",
            "season_id",
            "user_id",
            "difficulty",
            "floor",
            "seed",
            "active",
            "stage_started",
            "battle_started",
            "current_node_id",
            "characters",
            "formation",
            "states",
            "keeping_artifact_id",
            "opening_aids",
            "infinite",
            "clear_records",
            "season_points",
            "preset_members",
            "seen_operations",
            "shops",
            *kamazone_shelter.defaults(),
            *kamazone_battle.defaults(),
            *kamazone_events.defaults(),
        }
        or type(value["version"]) is not int
        or value["version"] != 1
        or not isinstance(value["source_sha256"], str)
        or len(value["source_sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in value["source_sha256"])
        or any(
            not integer(value[k], minimum=1)
            for k in ("season_id", "user_id", "difficulty", "floor", "current_node_id")
        )
        or not integer(value["seed"], maximum=0x7FFFFFFFFFFFFFFF)
        or type(value["active"]) is not bool
        or type(value["stage_started"]) is not bool
        or type(value["battle_started"]) is not bool
        or type(value["infinite"]) is not bool
        or not integer(value["season_points"])
        or not isinstance(value["clear_records"], dict)
        or any(
            not k.isdecimal()
            or not integer(int(k), minimum=1, maximum=32)
            or not integer(v, minimum=1)
            for k, v in value["clear_records"].items()
        )
        or not isinstance(value["preset_members"], list)
        or len(value["preset_members"]) > 4
        or not isinstance(value["characters"], list)
        or len(value["characters"]) > 4
        or any(not integer(i, minimum=1) for i in value["characters"])
        or len(set(value["characters"])) != len(value["characters"])
        or value["formation"] is not None
        and not valid_formation(value["formation"])
        or not isinstance(value["states"], dict)
        or len(value["states"]) > 128
        or any(
            not k.isascii() or not k.isdecimal() or str(int(k)) != k or not integer(v, maximum=15)
            for k, v in value["states"].items()
        )
        or not isinstance(value["seen_operations"], list)
        or len(value["seen_operations"]) > 64
        or any(not isinstance(i, str) or not 1 <= len(i) <= 160 for i in value["seen_operations"])
        or len(set(value["seen_operations"])) != len(value["seen_operations"])
        or not kamazone_battle.valid_state(value)
        or not kamazone_shop.valid(value["shops"])
        or not kamazone_shelter.valid(value)
        or not kamazone_events.valid(value)
        or not kamazone_aids.valid(value)
    ):
        raise ValueError("Invalid local Kama-ZONE run state")
    return value


def owner(account):
    user = account.profile().get("User", {})
    roster = user.get("Characters")
    if (
        not integer(user.get("Id"), minimum=1)
        or not isinstance(roster, list)
        or any(not isinstance(r, dict) or not integer(r.get("Id"), minimum=1) for r in roster)
    ):
        raise ValueError("Kama-ZONE challenge requires a valid owned roster")
    return user["Id"], {r["Id"] for r in roster}
