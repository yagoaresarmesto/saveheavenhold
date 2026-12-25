# SPDX-License-Identifier: Apache-2.0
"""Guarded Orbital deployment, entry/exit and progress-only victories."""

import hashlib
import json
from functools import lru_cache

from guardian_tales.content.static_tables import source_tables
from guardian_tales.content.versions import build_for, manifest_version
from guardian_tales.core.limits import MAX_REVISION
from guardian_tales.runtime.packet_reader import MAX_PACKET
from guardian_tales.teams.presets import integer, owned_party_preset

ORBITAL_ENTRY_ROUTE = "/tower-infinity/start-stage"
ORBITAL_EXIT_ROUTE = "/tower-infinity/end-stage"
ORBITAL_FORMATION_ROUTE = "/tower-infinity/save-formation"
# Floor 1501 is the final record room in the 3.57.0 catalog.
LAST_SELECTABLE_FLOOR = 1500
# The pinned client keeps four party-slot positions on a 20-cell deployment grid.
FORMATION_SIZE = 4
FORMATION_CELLS = 20


def create_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS orbital_completion_requests "
        "(operation_id TEXT PRIMARY KEY, request TEXT NOT NULL, "
        "floor_before INTEGER NOT NULL, floor_after INTEGER NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS orbital_formation_requests "
        "(operation_id TEXT PRIMARY KEY, request TEXT NOT NULL)"
    )


def save_formation(store, body, operation_id):
    if (
        not isinstance(body, dict)
        or set(body) != {"Positions"}
        or not isinstance(body["Positions"], list)
        or len(body["Positions"]) != FORMATION_SIZE
        or any(
            not integer(position, 1) or position > FORMATION_CELLS for position in body["Positions"]
        )
        or len(set(body["Positions"])) != FORMATION_SIZE
        or not isinstance(operation_id, str)
        or not 1 <= len(operation_id) <= 200
        or store.account.needs_prologue()
    ):
        raise ValueError("Save four distinct Orbital deployment positions between 1 and 20")
    encoded = json.dumps(body, separators=(",", ":"))
    profile = store.account.profile()
    progress = profile["UserProgress"]
    previous = store.db.execute(
        "SELECT request FROM orbital_formation_requests WHERE operation_id=?", (operation_id,)
    ).fetchone()
    if previous:
        if previous[0] != encoded:
            raise ValueError("Orbital formation identity was reused for a different deployment")
        return {"UserProgress": progress}
    tower, revision = progress.get("TowerInfinity"), progress.get("Cas")
    if (
        not isinstance(tower, dict)
        or type(tower.get("Floor")) is not int
        or not -0x7FFFFFFF <= tower["Floor"] <= 0x7FFFFFFF
        or type(revision) is not int
        or not 0 <= revision <= MAX_REVISION
    ):
        raise ValueError("Invalid saved Orbital progress or revision")
    formation = tower.get("Formation")
    if formation is not None and (
        not isinstance(formation, dict) or not integer(formation.get("Id"))
    ):
        raise ValueError("Invalid saved Orbital formation")
    changed = formation is None or formation.get("Positions") != body["Positions"]
    if changed:
        if revision == MAX_REVISION:
            raise ValueError("Orbital formation revision overflow")
        if formation is None:
            # TowerInfinityDataExtension.GetFormation creates this same legacy
            # object when it is absent. Its separate Formations map is untouched.
            formation = tower["Formation"] = {"Id": 0}
        formation["Positions"] = list(body["Positions"])
        progress["Cas"] += 1
    with store.db:
        if changed:
            store.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
        store.db.execute(
            "INSERT INTO orbital_formation_requests VALUES(?,?)", (operation_id, encoded)
        )
    # The native confirmation callback also copies its submitted positions into
    # the current legacy formation. Supply the current progress resource/Cas.
    return {"UserProgress": progress}


def validated_floors(ids):
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 10000
        or any(not integer(floor, 1) for floor in ids)
        or len(ids) != len(set(ids))
    ):
        raise ValueError("Invalid Orbital entry floor catalog")
    return frozenset(ids)


@lru_cache(maxsize=2)
def installed_floor_data(manifest_path, source, manifest_mtime, source_mtime):
    # The modification times invalidate the derived list when a pack is replaced.
    manifest = json.loads(manifest_path.read_bytes())
    if not build_for(manifest_version(manifest)).derive_orbital_floors:
        raise ValueError("This pack requires explicit Orbital catalogs")
    declared = manifest.get("references")
    record = declared.get(source.name) if isinstance(declared, dict) else None
    if not isinstance(record, dict) or not 5 <= source.stat().st_size <= MAX_PACKET:
        raise ValueError("Missing or invalid Orbital static table reference")
    body = source.read_bytes()
    if record.get("sha256") != hashlib.sha256(body).hexdigest() or record.get("bytes") != len(body):
        raise ValueError("Orbital static tables do not match the installed manifest")
    table = source_tables(body).get("infinitytowerfloors")
    rows = json.loads(table[1]) if table else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Missing or invalid infinitytowerfloors table")
    return validated_floors([row.get("Floor") for row in rows]), frozenset(declared)


def derived_floors(references, missing):
    manifest = references.directory.parent / "content-manifest.json"
    source = references.directory / "static_data_get.bin"
    if not manifest.is_file() or not source.is_file():
        raise ValueError(f"Missing Orbital catalog: {missing}")
    floors, declared = installed_floor_data(
        manifest, source, manifest.stat().st_mtime_ns, source.stat().st_mtime_ns
    )
    if missing in declared:
        raise ValueError(f"Orbital catalog missing from the installed pack: {missing}")
    return floors


def require_no_reward_policy(references):
    path = references.directory / "orbital_completion_catalog.json"
    if not path.exists():
        # Binary-only Global 3.58 and KR 3.59 installations use progress-only victories.
        derived_floors(references, path.name)
        return
    if not path.is_file() or path.stat().st_size > 4096:
        raise ValueError("Orbital victories require an explicit no-reward completion policy")
    value = references.json(path.name)
    if (
        not isinstance(value, dict)
        or set(value) != {"client", "no_rewards"}
        or value["client"] != references.client
        or value["no_rewards"] is not True
    ):
        raise ValueError("Invalid no-reward Orbital completion policy")


def load_entry_floors(references):
    path = references.directory / "orbital_entry_catalog.json"
    if not path.exists():
        return derived_floors(references, path.name)
    if not path.is_file() or path.stat().st_size > 128 * 1024:
        raise ValueError("Orbital entry requires a matching external floor catalog")
    value = references.json(path.name)
    if (
        not isinstance(value, dict)
        or set(value) != {"client", "floors"}
        or value["client"] != references.client
    ):
        raise ValueError("Invalid Orbital entry floor catalog")
    return validated_floors(value["floors"])


def profile_for_floor(store, floor):
    floors = load_entry_floors(store.references)
    profile = store.account.profile()
    tower = profile["UserProgress"].get("TowerInfinity")
    if (
        not isinstance(tower, dict)
        or type(tower.get("Floor")) is not int
        or not -0x7FFFFFFF <= tower["Floor"] <= 0x7FFFFFFF
        or floor not in floors
        or floor > abs(tower["Floor"]) + 1
    ):
        raise ValueError("Orbital floor is not configured or is beyond saved progress")
    return profile


def enter(store, body):
    if (
        not isinstance(body, dict)
        or set(body) != {"floor", "presetId"}
        or not integer(body["floor"], 1)
        or not integer(body["presetId"], 1)
        or store.account.needs_prologue()
    ):
        raise ValueError("Orbital entry requires a floor, saved preset and completed prologue")
    profile = profile_for_floor(store, body["floor"])
    owned_party_preset(store.db, profile, body["presetId"])
    # The native success callback uses its existing floor spec and selected
    # preset, ignoring the response body. This trial authorizes loading only:
    # no selected-party migration, payment, attempt record, clear or reward.
    return {}


def end(store, body, operation_id=None):
    if (
        not isinstance(body, dict)
        or set(body) != {"floor", "isCleared", "damages"}
        or not integer(body["floor"], 1)
        or type(body["isCleared"]) is not bool
        or not isinstance(body["damages"], list)
        or len(body["damages"]) > 4
        or any(not integer(damage) for damage in body["damages"])
        or store.account.needs_prologue()
    ):
        raise ValueError(
            "Orbital exits require a floor, Boolean clear flag and bounded party damage"
        )
    if not body["isCleared"]:
        profile_for_floor(store, body["floor"])
        # The native callback skips absent AddedItems/TowerInfinity and can exit.
        # No attempt, damage, floor, reward or revision is saved for non-clear exits.
        return {}
    if not isinstance(operation_id, str) or not 1 <= len(operation_id) <= 200:
        raise ValueError("Orbital victory requires a valid request identity")
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
    profile = store.account.profile()
    previous = store.db.execute(
        "SELECT request FROM orbital_completion_requests WHERE operation_id=?", (operation_id,)
    ).fetchone()
    if previous:
        if previous[0] != encoded:
            raise ValueError("Orbital completion retry differs from the saved request")
        return {
            "UserProgress": profile["UserProgress"],
            "TowerInfinity": profile["UserProgress"]["TowerInfinity"],
        }
    require_no_reward_policy(store.references)
    profile = profile_for_floor(store, body["floor"])
    progress = profile["UserProgress"]
    if type(progress.get("Cas")) is not int or not 0 <= progress["Cas"] <= MAX_REVISION:
        raise ValueError("Invalid saved progress revision")
    tower = progress["TowerInfinity"]
    before = tower["Floor"]
    advanced = body["floor"] > abs(before)
    if advanced:
        if progress["Cas"] == MAX_REVISION:
            raise ValueError("Progress revision exceeds the supported range")
        # Explicit local policy: the highest reported clear is stored positively.
        # Repeating an older floor retains the saved signed value and revision.
        tower["Floor"] = body["floor"]
        progress["Cas"] += 1
    with store.db:
        if advanced:
            store.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
        store.db.execute(
            "INSERT INTO orbital_completion_requests VALUES(?,?,?,?)",
            (operation_id, encoded, before, tower["Floor"]),
        )
    # No inventory, assets, user revision, mission credit or reward notices change.
    return {"UserProgress": progress, "TowerInfinity": tower}
