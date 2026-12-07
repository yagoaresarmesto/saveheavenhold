# SPDX-License-Identifier: Apache-2.0
"""Reconstruct story handle and interaction catalogs from supplied KONG maps."""

import json
import re
import struct

TILE_PROP = re.compile(rb"\x11Tilemaps\.TileProp")


def read_string(data, offset, limit):
    length = 0
    for shift in range(0, 35, 7):
        if offset >= limit:
            break
        byte = data[offset]
        offset += 1
        length |= (byte & 127) << shift
        if byte < 128:
            end = offset + length
            if end <= limit <= len(data):
                return data[offset:end].decode("utf-8"), end
            break
    raise ValueError("Invalid tilemap string")


def handles(data):
    if len(data) < 28 or not data.startswith(b"KONG"):
        raise ValueError("Invalid KONG tilemap")
    version = struct.unpack_from("<I", data, 4)[0]
    if not 11 <= version <= 16:
        raise ValueError("Unsupported KONG tilemap version")
    at = 24

    def count():
        nonlocal at
        if at + 4 > len(data):
            raise ValueError("Truncated tilemap count")
        value = struct.unpack_from("<I", data, at)[0]
        at += 4
        if value > 100000:
            raise ValueError("Invalid tilemap count")
        return value

    def string():
        nonlocal at
        value, at = read_string(data, at, len(data))
        return value

    for _ in range(count()):
        string()
        for _ in range(count()):
            string()
    at += (version >= 12) + (version >= 15)
    if version >= 16:
        string()
    result = {}
    for _ in range(count()):
        if at >= len(data):
            raise ValueError("Truncated tilemap handle kind")
        kind = str(data[at])
        at += 1
        if kind in result:
            raise ValueError("Duplicate tilemap handle kind")
        row = {}
        for index in range(count()):
            value = string()
            if index and value:
                if value in row:
                    raise ValueError("Duplicate tilemap handle name")
                row[value] = index
        result[kind] = row
    return result


def catalog(data):
    names = handles(data)
    by_id = {kind: {i: name for name, i in row.items()} for kind, row in names.items()}
    events = {}

    def add(key, kind, index, value):
        name = by_id.get(kind, {}).get(index)
        if name:
            events.setdefault(key, {})[name] = value

    def item(row):
        value = {"ItemSpecId": int(row["ItemId"]), "Amount": int(row.get("Amount", 1))}
        if row.get("Level"):
            value["Level"] = int(row["Level"])
        return value

    for match in TILE_PROP.finditer(data):
        at = match.end()
        if at + 12 > len(data):
            raise ValueError("Truncated tilemap property")
        size, version, index = struct.unpack_from("<III", data, at)
        if version not in (2, 3, 5) or not index:
            continue
        value, _ = read_string(data, at + 12, at + 4 + size)
        if not value:
            continue
        prop = json.loads(value)
        interaction = prop.get("Interactable") or {}
        move = interaction.get("MoveStage") or {}
        target = move.get("OpenStageName")
        if interaction.get("ClearExit") is True:
            add("exits", "7", index, target or None)
        elif move.get("OpenWaypoint") and not target:
            add("inner_exits", "7", index, True)
        behavior = prop.get("FieldObjectBehaviour") or {}
        if behavior.get("Items"):
            add("boxes", "5", index, [item(r) for r in behavior["Items"] if r.get("ItemId")])
        if behavior.get("Item", {}).get("ItemId"):
            add("items", "4", index, item(behavior["Item"]))
        if behavior.get("OpenStageName"):
            add("discoveries", "1", index, behavior["OpenStageName"])
    return {"handles": names, "events": events}
