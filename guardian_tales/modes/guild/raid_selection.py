# SPDX-License-Identifier: Apache-2.0
"""Publish Guild Raid rotations atomically and handle the raid-season commands."""

import argparse
import json
import os
import tempfile

from guardian_tales.content.reference import ReferenceData
from guardian_tales.runtime.state_lock import StateLock

from .raid_catalog import (
    SELECTION,
    find_season,
    integer,
    load_catalog,
    load_selection,
    validate_attacks,
)

SELECTION_LOCK = ".raid_season.lock"


class RaidSelectionChanged(ValueError):
    """A browser submitted a selection based on an older Raid revision."""


def select_season(
    references,
    season_id=None,
    *,
    lineup=None,
    hp_per_bar=None,
    expected_revision=None,
    attacks=None,
):
    if attacks is not None:
        if lineup is None:
            raise ValueError("ATK choices require a custom Raid rotation")
        validate_attacks(attacks)
    if hp_per_bar is not None and (lineup is None or not integer(hp_per_bar)):
        raise ValueError("Custom Raid HP per bar must be a positive 32-bit integer")
    catalog = load_catalog(references)
    if lineup is None:
        season = find_season(catalog, season_id)
    else:
        season = min(catalog["seasons"], key=lambda s: s["season_id"])
    with StateLock(references.directory, filename=SELECTION_LOCK):
        previous = load_selection(references) or {}
        if expected_revision is not None and expected_revision != previous.get(
            "static_data_revision", 0
        ):
            raise RaidSelectionChanged(
                "The Raid selection changed. Reload the panel before applying."
            )
        return publish_selection(references, season, lineup, hp_per_bar, previous, attacks=attacks)


def publish_selection(references, season, lineup, hp_per_bar, previous, *, attacks=None):
    from guardian_tales.core.atomic import atomic_replace

    from .raid_static import prepare

    manifest = prepare(
        references,
        season,
        previous.get("static_data_revision", 0),
        lineup=lineup,
        attacks=attacks,
        rotation_tables=previous.get("rotation_tables", False),
        hp_per_bar=hp_per_bar,
    )
    # Publish the immutable static body before atomically switching selection.
    # The client must reload its tables; SQLite and global time are untouched.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=references.directory, prefix=".raid-", delete=False
        ) as stream:
            temporary = stream.name
            json.dump(
                {"client": references.client, "season_id": season["season_id"], **manifest}, stream
            )
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        atomic_replace(temporary, references.directory / SELECTION)
        temporary = None
    finally:
        if temporary is not None:
            os.unlink(temporary)
    return manifest.get("custom_season", season)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Select fresh local raid content without rewards")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("list", "set", "custom"):
        command = commands.add_parser(action)
        command.add_argument("--reference-dir", help="Same reference directory as the backend")
        if action == "set":
            command.add_argument("season_id", type=int)
        elif action == "custom":
            command.add_argument("lineup", help="Four comma-separated boss and element pairs")
            command.add_argument(
                "--hp-per-bar", type=int, help="Practice HP per bar for all four bosses"
            )
    args = parser.parse_args(argv)
    references = ReferenceData(args.reference_dir)
    try:
        if args.action in ("set", "custom"):
            from .guild_war_static import SELECTION as WAR_SELECTION

            if args.action == "custom":
                from .raid_custom import parse_lineup

                lineup = parse_lineup(args.lineup)
                season = select_season(references, lineup=lineup, hp_per_bar=args.hp_per_bar)
            else:
                season = select_season(references, args.season_id)
            result = {
                "selected_season_id": season["season_id"],
                "apply": "Fully close and reopen the game so its static tables reload; reconnect is insufficient",
                "scope": "The selected Raid is active on the local calendar. Combat is experimental.",
            }
            if (references.directory / WAR_SELECTION).exists():
                result["scope"] = "Selected lineup is available for off-season Raid practice"
                result["visibility"] = (
                    "Open Guild Raid from the Guild menu while Guild War is active"
                )
            if args.action == "custom":
                result["lineup"] = [
                    f"{boss.title()} ({element.title()})" for boss, element in lineup
                ]
                result["hp_per_bar"] = season["first_round"]["boss_hp_bar"]
        else:
            catalog = load_catalog(references)
            selection = load_selection(references)
            selected = selection["season_id"] if selection else catalog["default_season_id"]
            find_season(catalog, selected)
            print("Selected  Season  Boss set  Original regional period")
            for season in sorted(catalog["seasons"], key=lambda s: s["season_id"]):
                marker = "*" if season["season_id"] == selected else " "
                if marker == "*" and selection and "custom_season" in selection:
                    season = selection["custom_season"]
                    marker = "* custom"
                period = season["period"]
                print(
                    f"{marker:>8}  {season['season_id']:>6}  {season['boss_set']:>8}  "
                    f"{period['from']} - {period['to']}"
                )
            if selection is not None and "static_data_sha256" in selection:
                print("Local calendar prepared. Fully restart the game after each selection.")
            else:
                print("Calendar not prepared. Run raid-season set ID, then fully restart the game.")
            return
    except (ValueError, OSError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
