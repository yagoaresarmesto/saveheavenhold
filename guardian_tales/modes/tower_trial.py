# SPDX-License-Identifier: Apache-2.0
"""Set normal Tower floor 50 to level 130 or restore its original level."""

import argparse
import json
from functools import lru_cache

from guardian_tales.content.reference import ReferenceData
from guardian_tales.content.stage_levels import pack_stage_levels
from guardian_tales.modes.guild.punchking_static import atomic_write
from guardian_tales.modes.guild.raid_static import decode, records
from guardian_tales.runtime.state_lock import StateLock
from guardian_tales.settlement.village import integer

STAGE_ID = 202010050
LEVEL = 130
SELECTION = "tower_floor_50_trial.json"


def selection(references):
    path = references.directory / SELECTION
    if not path.exists():
        return False, 0
    data = references.json(SELECTION)
    if (
        not isinstance(data, dict)
        or type(data.get("enabled")) is not bool
        or not integer(data.get("revision"), minimum=1)
    ):
        raise ValueError("Invalid Tower floor 50 settings")
    return data["enabled"], data["revision"]


@lru_cache(maxsize=2)
def prepare(body, enabled, revision):
    lines, tables = records(decode(body))
    if not {"stages", "__checksum__"} <= tables.keys():
        raise ValueError("Missing Tower stage tables")
    content = tables["stages"][1]
    stages = json.loads(content)
    matches = [row for row in stages if row.get("Id") == STAGE_ID]
    if (
        len(matches) != 1
        or matches[0].get("StageNo") != 50
        or "Tower" not in (matches[0].get("Event") or [])
    ):
        raise ValueError("Normal Tower floor 50 is missing from this catalog")
    level = matches[0].get("StandardLevel")
    if not isinstance(level, dict) or not integer(level.get("KakaoGlobal", level.get("Default"))):
        raise ValueError("Normal Tower floor 50 has no original Global enemy level")
    if enabled:
        level["KakaoGlobal"] = LEVEL - 1
        content = json.dumps(stages, ensure_ascii=False, separators=(",", ":"))
    return pack_stage_levels(lines, tables, content, revision, b"local-tower-floor-50-v1")


def configure(references, enabled):
    with StateLock(references.directory, filename=".tower_floor_50.lock"):
        current, revision = selection(references)
        if current != enabled:
            revision += 1
            prepare(references.read_bytes("static_data_get.bin"), enabled, revision)
            atomic_write(
                references.directory / SELECTION,
                json.dumps({"enabled": enabled, "revision": revision}).encode(),
            )
    return {
        "stage": STAGE_ID,
        "floor": 50,
        "level": LEVEL if enabled else "original",
        "revision": revision,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "restore"))
    parser.add_argument("--reference-dir", default="local/client-data/reference")
    args = parser.parse_args(argv)
    try:
        result = configure(ReferenceData(args.reference_dir), args.action == "enable")
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result))
