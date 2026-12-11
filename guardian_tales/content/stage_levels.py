# SPDX-License-Identifier: Apache-2.0
"""Publish a revised stages table and its matching client checksum."""

from guardian_tales.modes.guild.raid_static import compress, digest
from guardian_tales.settlement.village import integer


def pack_stage_levels(lines, tables, content, generation, namespace):
    revision = max(tables["stages"][2], tables["__checksum__"][2]) + generation
    if not integer(generation, minimum=1) or revision > 0x7FFFFFFF:
        raise ValueError("Stage enemy-level revision exceeds the native integer range")
    checksum = digest(
        namespace
        + b"\n"
        + tables["__checksum__"][1].encode()
        + b"\n"
        + str(generation).encode()
        + b"\n"
        + content.encode()
    )
    for name, value in (("stages", content), ("__checksum__", checksum)):
        at = tables[name][0]
        lines[at : at + 4] = [
            name + "\n",
            value + "\n",
            str(revision) + "\n",
            digest(value.encode()) + "\n",
        ]
    return compress("".join(lines).encode()), checksum
