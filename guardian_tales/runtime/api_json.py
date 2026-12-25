# SPDX-License-Identifier: Apache-2.0
"""Read game API JSON bodies and encode replies with the original sequence ID."""

import json
import struct

from guardian_tales.core.limits import INT_MAX

from .packet_reader import lz4_block
from .protocol import Packet, PacketError


def read_json_body(request):
    if request["body_type"] == 0:
        return None
    body = bytes.fromhex(request["body_hex"])
    if request["body_type"] == 2:
        if len(body) < 5:
            raise PacketError("Truncated compressed JSON body")
        body = lz4_block(body[:-4], struct.unpack_from("<I", body, len(body) - 4)[0])
    elif request["body_type"] != 1:
        raise PacketError("Unsupported bootstrap body type")
    if len(body) > 1024 * 1024:
        raise PacketError("Bootstrap JSON exceeds limit")
    try:

        def reject_constant(value):
            raise ValueError("Non-finite JSON number")

        return json.loads(body.decode("utf-8-sig"), parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise PacketError("Invalid bootstrap JSON") from exc


def json_response(request, value):
    # Unity reads this lifetime statistic as Int32, while the save retains the full total.
    record = value.get("UserRecord") if isinstance(value, dict) else None
    if isinstance(record, dict):
        total = record.get("AddCharacterExperienceAmount")
        if type(total) is int and total > INT_MAX:
            value = {**value, "UserRecord": {**record, "AddCharacterExperienceAmount": INT_MAX}}
    # Observed responses have an empty Api and echo the request SequenceId.
    return Packet(
        packet_type=1,
        body_type=1,
        sequence_id=request["sequence_id"],
        body=json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode(
            "utf-8"
        ),
    )
