# SPDX-License-Identifier: Apache-2.0
"""Normal Tower floor 40 uses one dedicated bad_fairy monster slot."""

import hashlib
import json
from functools import lru_cache

from guardian_tales.content.native_rows import binary_rows, pack_rows
from guardian_tales.content.static_tables import digest, record_bytes, source_tables
from guardian_tales.modes import tower_catalog
from guardian_tales.modes.solo_dungeons import region

from .tower_boss_options import OPTIONS

STAGE = 202010040
SLOT = 100142


@lru_cache(maxsize=2)
def catalog(source):
    tables = source_tables(source)
    if not {"monsters", "monsters-bin", "stages"} <= tables.keys():
        return {}
    stage = next((s for s in json.loads(tables["stages"][1]) if s["Id"] == STAGE), None)
    if not stage or region(stage.get("Tilemap")) != "tower_boss_6":
        return {}
    monsters = {m["Id"]: m for m in json.loads(tables["monsters"][1])}
    if monsters.get(SLOT, {}).get("Name") != "bad_fairy":
        return {}
    known = {
        ident: (key, style, tower_catalog.sprite(monsters[ident]), element, category)
        for ident, (key, style, _, element, _, category) in OPTIONS.items()
        if monsters.get(ident, {}).get("Name") == key and monsters[ident].get("Class") == style
    }
    known.update(tower_catalog.discover(tables, monsters, OPTIONS.keys() | {SLOT}))
    return known


def choices(source, refs=None):
    rows = catalog(source)
    keys = tuple(row[0] for i, row in rows.items() if i not in OPTIONS)
    labels = (
        tower_catalog.localized(refs.directory, hashlib.sha256(source).hexdigest(), keys)
        if refs and keys
        else {}
    )
    result = []
    families = {}
    for ident, (key, style, asset, element, category) in rows.items():
        if ident in OPTIONS:
            _, _, name, _, phase, _ = OPTIONS[ident]
        else:
            name = tower_catalog.display_name(key, labels.get(key))
            phase = tower_catalog.phase(key)
        group = (category, asset or key, phase)
        family = families.setdefault(group, ident)
        if ident in OPTIONS:
            family = ident
        result.append(
            dict(
                id=ident,
                name=name,
                element=element,
                phase=phase,
                category=category,
                key=key,
                family=family,
            )
        )
    return tuple(result)


def replace(lines, tables, boss, revision, *, expected=None):
    # Keep the map lookup key and its native name hash. The source boss is untouched.
    text = tables["monsters"][1]
    binary = tables["monsters-bin"][1]
    if boss:
        monsters = json.loads(text)
        rows = binary_rows(binary, max_count=100000)
        original = next((m for m in monsters if m["Id"] == SLOT), None)
        target = next((m for m in monsters if m["Id"] == boss), None)
        if (
            not original
            or original["Name"] != "bad_fairy"
            or not target
            or (target["Name"], target["Class"]) != (expected or OPTIONS.get(boss, ()))[:2]
            or not any(i == SLOT and json.loads(raw)["Name"] == "bad_fairy" for i, _, raw in rows)
        ):
            raise ValueError("Floor 40 boss unavailable in this catalog")
        replacement = dict(target, Id=SLOT, Name="bad_fairy")
        monsters[monsters.index(original)] = replacement
        text = json.dumps(monsters, ensure_ascii=False, separators=(",", ":"))
        new = json.dumps(replacement, ensure_ascii=False, separators=(",", ":")).encode()
        binary = pack_rows([(i, h, new if i == SLOT else raw) for i, h, raw in rows])
    # Restoring also publishes newer revisions for both stock tables.
    for name, value in (("monsters", text), ("monsters-bin", binary)):
        at, _, old = tables[name]
        version = old + revision
        if version > 0x7FFFFFFF:
            raise ValueError("Tower boss revision exceeds the native integer range")
        lines[at : at + 4] = [
            line + "\n" for line in (name, value, str(version), digest(record_bytes(name, value)))
        ]
