# SPDX-License-Identifier: Apache-2.0
"""Read and validate Guild Raid catalogs, saved selections and static manifests."""

import base64
from datetime import datetime

CATALOG = "guild_raid_entry_catalog.json"
SELECTION = "guild_raid_selection.json"
MANIFEST_KEYS = {"static_data_sha256", "static_data_checksum", "static_data_revision"}


def integer(value, minimum=1):
    return type(value) is int and minimum <= value <= 0x7FFFFFFF


def load_catalog(references):
    path = references.directory / CATALOG
    if not path.is_file() or path.stat().st_size > 256 * 1024:
        raise ValueError("Local raid entry requires an explicit matching season catalog")
    value = references.json(CATALOG)
    if (
        not isinstance(value, dict)
        or set(value)
        != {
            "client",
            "fresh_local",
            "default_season_id",
            "seasons",
            "daily_entries",
            "max_retry",
            "play_time_ms",
        }
        or value["client"] != references.client
        or value["fresh_local"] is not True
        or not integer(value["default_season_id"])
        or not integer(value["daily_entries"])
        or value["daily_entries"] > 100
        or not integer(value["max_retry"], 0)
        or value["max_retry"] > 100
        or not integer(value["play_time_ms"])
        or value["play_time_ms"] > 3600000
    ):
        raise ValueError("Invalid local raid season policy")
    seasons = value["seasons"]
    if not isinstance(seasons, list) or not 1 <= len(seasons) <= 1000:
        raise ValueError("Invalid local raid season list")
    for season in seasons:
        validate_season(season)
    ids = {s["season_id"] for s in seasons}
    if len(ids) != len(seasons) or value["default_season_id"] not in ids:
        raise ValueError("Duplicate raid seasons or unknown default season")
    return value


def validate_season(value):
    if (
        not isinstance(value, dict)
        or set(value) != {"season_id", "boss_set", "round_set", "period", "bosses", "first_round"}
        or any(not integer(value[k]) for k in ("season_id", "boss_set", "round_set"))
    ):
        raise ValueError("Invalid local raid season")
    period, bosses, first = (value[k] for k in ("period", "bosses", "first_round"))
    if not isinstance(period, dict) or set(period) != {"from", "to"}:
        raise ValueError("Invalid local raid season period")
    try:
        dates = [datetime.fromisoformat(period[k]) for k in ("from", "to")]
        if any(d.tzinfo is None or d.utcoffset() is None for d in dates) or dates[0] >= dates[1]:
            raise ValueError("Invalid local raid season period")
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid local raid season period") from exc
    if (
        not isinstance(bosses, list)
        or len(bosses) != 4
        or any(
            not isinstance(b, dict)
            or set(b) != {"slot", "id", "stage_id"}
            or any(not integer(b[k]) for k in b)
            for b in bosses
        )
        or sorted(b["slot"] for b in bosses) != [1, 2, 3, 4]
        or len({b["id"] for b in bosses}) != 4
        or not isinstance(first, dict)
        or set(first) != {"number", "score", "buff_level", "boss_hp_bar"}
        or type(first["number"]) is not int
        or first["number"] != 1
        or any(not integer(first[k]) for k in ("score", "boss_hp_bar"))
        or not integer(first["buff_level"], 0)
    ):
        raise ValueError("Invalid local raid boss or first-round catalog")


def find_season(catalog, season_id, selection=None):
    if integer(season_id):
        for season in catalog["seasons"]:
            if season["season_id"] == season_id:
                if selection is not None and selection["season_id"] == season_id:
                    return selection.get("custom_season", season)
                return season
    raise ValueError("Unknown local raid season; use raid-season list")


def validate_manifest(selection):
    sha256 = selection["static_data_sha256"]
    checksum = selection["static_data_checksum"]
    revision = selection["static_data_revision"]
    if (
        not isinstance(sha256, str)
        or len(sha256) != 64
        or any(c not in "0123456789abcdef" for c in sha256)
    ):
        raise ValueError("Invalid local raid static body digest")
    try:
        valid_checksum = (
            isinstance(checksum, str) and len(base64.b64decode(checksum, validate=True)) == 32
        )
    except ValueError:
        valid_checksum = False
    if not valid_checksum or type(revision) is not int or not 1 <= revision <= 0x7FFFFFFF:
        raise ValueError("Invalid local raid static checksum or revision")


def validate_attacks(attacks):
    if (
        not isinstance(attacks, list)
        or len(attacks) != 4
        or any(value is not None and not integer(value) for value in attacks)
    ):
        raise ValueError("Expected four Raid ATK choices (null for automatic)")


def load_selection(references):
    path = references.directory / SELECTION
    if path.exists():
        if not path.is_file() or path.stat().st_size > 1024:
            raise ValueError("Invalid local raid selection file")
        selection = references.json(SELECTION)
        if (
            not isinstance(selection, dict)
            or set(selection) - {"rotation_tables", "custom_season", "custom_attacks"}
            not in ({"client", "season_id"}, {"client", "season_id"} | MANIFEST_KEYS)
            or selection["client"] != references.client
            or not integer(selection["season_id"])
        ):
            raise ValueError("Invalid local raid selection")
        if MANIFEST_KEYS <= selection.keys():
            validate_manifest(selection)
        if "rotation_tables" in selection and (
            selection["rotation_tables"] is not True or not MANIFEST_KEYS <= selection.keys()
        ):
            raise ValueError("Invalid local Raid rotation flag")
        if "custom_attacks" in selection:
            if "custom_season" not in selection:
                raise ValueError("ATK choices require a custom Raid rotation")
            validate_attacks(selection["custom_attacks"])
        if "custom_season" in selection:
            custom = selection["custom_season"]
            validate_season(custom)
            if (
                not selection.get("rotation_tables")
                or custom["season_id"] != selection["season_id"]
            ):
                raise ValueError("Invalid local Raid rotation selection")
        return selection
    return None


def selected_season(references, catalog=None):
    catalog = load_catalog(references) if catalog is None else catalog
    season_id = catalog["default_season_id"]
    selection = load_selection(references)
    if selection is not None:
        season_id = selection["season_id"]
    return find_season(catalog, season_id, selection)
