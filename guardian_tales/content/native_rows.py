# SPDX-License-Identifier: Apache-2.0
"""Read and pack indexed rows from native static tables."""

import base64
import json
import struct
from datetime import datetime

from guardian_tales.modes.guild.raid_static import compress, decode

HEADER = struct.Struct("<4sIII")
ENTRY = struct.Struct("<IQHH")


def same_definition(left, right):
    if left.keys() != right.keys():
        return False
    for key in left:
        if left[key] == right[key]:
            continue
        if (
            key not in ("DateFrom", "DateTo")
            or not isinstance(left[key], dict)
            or not isinstance(right[key], dict)
            or left[key].keys() != right[key].keys()
        ):
            return False
        for region, value in left[key].items():
            other = right[key][region]
            if value != other and (
                not isinstance(value, str)
                or not isinstance(other, str)
                or datetime.fromisoformat(value) != datetime.fromisoformat(other)
            ):
                return False
    return True


def binary_rows(encoded, *, require_id=True, max_count=10000):
    return read_binary_rows(
        base64.b64decode(encoded, validate=True), require_id=require_id, max_count=max_count
    )


def read_binary_rows(data, *, require_id=True, max_count=10000):
    if len(data) < HEADER.size:
        raise ValueError("Missing native table binary header")
    magic, version, count, blocks = HEADER.unpack_from(data)
    end = HEADER.size + count * ENTRY.size
    start = (end + blocks * 2 + 3) & ~3
    if (
        magic != b"k1ng"
        or version != 1
        or not 1 <= count <= max_count
        or not 1 <= blocks <= count
        or start > len(data)
    ):
        raise ValueError("Invalid native table binary layout")
    lengths = struct.unpack_from("<" + "H" * blocks, data, end)
    if start + sum(lengths) != len(data):
        raise ValueError("Invalid native table binary block lengths")
    chunks = []
    for length in lengths:
        chunks.append(decode(data[start : start + length]))
        start += length
    offsets = [0] * blocks
    result = []
    for ident, name_hash, block, length in ENTRY.iter_unpack(data[HEADER.size : end]):
        if block >= blocks or not length:
            raise ValueError("Invalid table binary record reference")
        offset = offsets[block]
        raw = chunks[block][offset : offset + length]
        offsets[block] += length
        if len(raw) != length or (require_id and json.loads(raw).get("Id") != ident):
            raise ValueError("Table binary record does not match its index")
        result.append((ident, name_hash, raw))
    if offsets != list(map(len, chunks)) or len({r[0] for r in result}) != count:
        raise ValueError("Ambiguous table binary records")
    return result


def pack_rows(rows):
    index, chunks, pending = [], [], bytearray()
    for ident, name_hash, raw in rows:
        if not 0 < len(raw) <= 64000:
            raise ValueError("Record exceeds the native record limit")
        if len(pending) + len(raw) > 64000:
            chunks.append(compress(bytes(pending)))
            pending.clear()
        index.append(ENTRY.pack(ident, name_hash, len(chunks), len(raw)))
        pending.extend(raw)
    if pending:
        chunks.append(compress(bytes(pending)))
    if not chunks or any(len(chunk) > 65535 for chunk in chunks):
        raise ValueError("Record exceeds the native block limit")
    prefix = HEADER.pack(b"k1ng", 1, len(rows), len(chunks)) + b"".join(index)
    prefix += struct.pack("<" + "H" * len(chunks), *map(len, chunks))
    return base64.b64encode(prefix + b"\0" * (-len(prefix) % 4) + b"".join(chunks)).decode()
