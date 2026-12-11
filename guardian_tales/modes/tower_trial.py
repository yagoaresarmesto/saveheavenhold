# SPDX-License-Identifier: Apache-2.0
"""Set normal Tower floor 50 to level 130 or restore its original level."""

import argparse
import json

from guardian_tales.content.reference import ReferenceData

from . import tower_levels

STAGE_ID = 202010050


def configure(references, enabled):
    revision = tower_levels.set_level(references, STAGE_ID, 130 if enabled else None)
    return {
        "stage": STAGE_ID,
        "floor": 50,
        "level": 130 if enabled else "original",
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
