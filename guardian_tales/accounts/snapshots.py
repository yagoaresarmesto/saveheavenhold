# SPDX-License-Identifier: Apache-2.0
"""Validate and import a private account snapshot into a new local state directory."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from guardian_tales.runtime.state_lock import StateLock

from .snapshot_routes import ACCOUNT_READS as ACCOUNT_READS
from .snapshot_routes import IMPORTED_MUTATIONS
from .snapshot_routes import STARTUP_READS as STARTUP_READS
from .snapshot_validation import CLIENT as CLIENT
from .snapshot_validation import FORMAT as FORMAT
from .snapshot_validation import validate_snapshot

MAX_SNAPSHOT = 32 * 1024 * 1024
PRESET_OVERLAYS = (
    ("party_preset_state", "UserPartyPreset2"),
    ("character_list_preset_state", "UserCharacterListPreset"),
    ("multi_party_preset_state", "UserMultiPartyPreset"),
    ("coop_expedition_slots_state", "CoopExpeditionSlots"),
)


def create_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS imported_account "
        "(id INTEGER PRIMARY KEY CHECK(id=1), source_sha256 TEXT NOT NULL, "
        "imported_at TEXT NOT NULL, startup_reads TEXT NOT NULL, stage_progresses TEXT NOT NULL)"
    )


def is_imported(db):
    return db.execute("SELECT 1 FROM imported_account WHERE id=1").fetchone() is not None


def preserved_read(db, route):
    if (
        route in ("/collection/list-all", "/collection/list-new")
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='equipment_book'"
        ).fetchone()
    ):
        book = db.execute("SELECT value FROM equipment_book WHERE id=1").fetchone()
        if book:
            value = json.loads(book[0])
            if route == "/collection/list-all":
                return value
            return {k: value[k] for k in ("NewItems", "NewCustomCollections", "NewItemMastery")}
    row = db.execute("SELECT startup_reads FROM imported_account WHERE id=1").fetchone()
    if row is None:
        return None
    reads = json.loads(row[0])
    if route == "/collection/list-new":
        collection = reads["/collection/list-all"]["value"]
        return {
            key: collection[key] for key in ("NewItems", "NewCustomCollections", "NewItemMastery")
        }
    if route not in reads:
        return None
    value = reads[route]["value"]
    overlays = {
        "/preset/get-presets": PRESET_OVERLAYS,
        "/lobby-village/enter": (("village_state", "UserLobbyVillage"),),
    }
    for table, resource in overlays.get(route, ()):
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone():
            current = db.execute("SELECT value FROM " + table + " WHERE id=1").fetchone()
            if current:
                value = dict(value, **{resource: json.loads(current[0])})
    return value


def validate_preserved_request(route, body):
    if body in (None, {}):
        return
    if (
        route != "/lobby-village/enter"
        or not isinstance(body, dict)
        or set(body) != {"isPartial", "lastLobbyShopUpdated"}
        or type(body["isPartial"]) is not bool
    ):
        raise ValueError("Unsupported parameters for a preserved startup read")
    # A clean installation has no shop cache. Both cache hints still receive the
    # preserved full village; they never initialize or refresh shop state.
    timestamp = body["lastLobbyShopUpdated"]
    if timestamp is None:
        return
    if not isinstance(timestamp, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,7})?(?:Z|[+-]\d{2}:\d{2})",
        timestamp,
    ):
        raise ValueError("Unsupported parameters for a preserved startup read")
    try:
        datetime.fromisoformat(timestamp)
    except ValueError as error:
        raise ValueError("Invalid village shop cache timestamp") from error
    # These are native cache hints. This imported account returns its preserved
    # full village state with its current harvest clocks, without refreshing the shop.


def load_snapshot(path):
    def pairs(entries):
        result = {}
        for key, item in entries:
            if key in result:
                raise ValueError("Duplicate JSON key in account snapshot")
            result[key] = item
        return result

    def constant(value):
        raise ValueError("Non-finite JSON number in account snapshot")

    with Path(path).open("rb") as source:
        raw = source.read(MAX_SNAPSHOT + 1)
    if len(raw) > MAX_SNAPSHOT:
        raise ValueError("Account snapshot exceeds the supported size")
    try:
        value = json.loads(
            raw.decode("utf-8-sig"), object_pairs_hook=pairs, parse_constant=constant
        )
        validate_snapshot(value)
    except (UnicodeError, RecursionError, KeyError, TypeError) as error:
        raise ValueError("Invalid account snapshot structure") from error
    return value, hashlib.sha256(raw).hexdigest()


def summary(value, digest):
    user = value["profile"]["User"]
    return {
        "result": "PASS",
        "source_sha256": digest,
        "profile_sections": len(value["profile"]),
        "characters": len(user["Characters"]),
        "inventory_rows": sum(
            len(user[key]) for key in ("ItemWeapons", "ItemStackables", "ItemMiscs")
        ),
        "startup_reads": len(value["startup_reads"]),
        "preserved_stage_progresses": len(value["stage_progresses"]),
        "enabled_mutation_routes": sorted(IMPORTED_MUTATIONS),
        "scope": "Imported profile/startup reads with configured hero draws/wishlists, Orbital presets, stamina and village harvesting",
    }


def import_snapshot(path, data_dir):
    value, digest = load_snapshot(path)
    directory = Path(data_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    with StateLock(directory):
        if any(item.name != ".state.lock" for item in directory.iterdir()):
            raise ValueError("Snapshot import requires an empty state directory")
        temporary = None
        db = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=".snapshot-", suffix=".pending", dir=directory, delete=False
            ) as handle:
                temporary = Path(handle.name)
            db = sqlite3.connect(temporary)
            from guardian_tales.runtime.bootstrap import GuestStore

            GuestStore(db)
            with db:
                db.execute(
                    "UPDATE local_account SET profile=? WHERE id=1",
                    (json.dumps(value["profile"], separators=(",", ":")),),
                )
                db.execute(
                    "INSERT INTO imported_account VALUES(1,?,?,?,?)",
                    (
                        digest,
                        datetime.now(timezone.utc).isoformat(),
                        json.dumps(value["startup_reads"], separators=(",", ":")),
                        json.dumps(value["stage_progresses"], separators=(",", ":")),
                    ),
                )
            db.close()
            db = None
            # A hard link publishes the completed database without replacing an
            # existing file, including one created by an incompatible old server.
            os.link(temporary, directory / "server.sqlite3")
        finally:
            if db is not None:
                db.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)
                Path(str(temporary) + "-journal").unlink(missing_ok=True)
    return dict(
        summary(value, digest), imported=True, network_mutations_enabled=bool(IMPORTED_MUTATIONS)
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    inspect = commands.add_parser(
        "inspect", help="Validate a private snapshot without writing state"
    )
    inspect.add_argument("--input", type=Path, required=True)
    importer = commands.add_parser(
        "import", help="Import into an explicitly selected empty state directory"
    )
    importer.add_argument("--input", type=Path, required=True)
    importer.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "inspect":
            value, digest = load_snapshot(args.input)
            result = summary(value, digest)
        else:
            result = import_snapshot(args.input, args.data_dir)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        parser.exit(2, "Error: " + str(error) + "\n")
    print(json.dumps(result, indent=2))
