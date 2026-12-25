# SPDX-License-Identifier: Apache-2.0
"""Build static data responses in the existing override order for Global and KR."""

import struct

from guardian_tales.accounts.account_costs_static import (
    bootstrap_seed as account_costs_bootstrap_seed,
)
from guardian_tales.administration.head_hunter_static import (
    bootstrap_seed as head_hunter_bootstrap_seed,
)
from guardian_tales.administration.test_item_static import (
    bootstrap_seed as test_item_bootstrap_seed,
)
from guardian_tales.content.static_cache import selected_static_seed
from guardian_tales.content.static_tables import korean_wire_body
from guardian_tales.content.versions import is_kr
from guardian_tales.heroes import experimental_static
from guardian_tales.lobby_ui import lobby_notice
from guardian_tales.modes import tower_levels
from guardian_tales.modes.expedition import expedition
from guardian_tales.modes.guild import meteor_calendar
from guardian_tales.modes.kamazone import kamazone, kamazone_practice
from guardian_tales.modes.orbital import orbital_levels
from guardian_tales.modes.tetis import tetis_map_trial

from .bootstrap_routes import STATIC_SEEDS
from .protocol import Packet, PacketError


def respond(store, request, body, static_seed):
    route = request["api"]
    if route == "/static-data/device-specific-settings":
        if body not in (None, {}):
            raise PacketError("Device-specific settings accepts no parameters")
        # The native consumer expects LZ4-compressed static-item text, not JSON.
        # A blank line yields no overrides and retains its built-in DSP fallback.
        return Packet(
            packet_type=1,
            body_type=2,
            sequence_id=request["sequence_id"],
            body=b"\x10\n" + struct.pack("<I", 1),
        )
    filename, kind = STATIC_SEEDS[route]
    try:

        def parent(references, name, value):
            return account_costs_bootstrap_seed(references, name, value, static_seed)

        def expedition_seed(references, name, value):
            return expedition.bootstrap_seed(references, name, value, parent)

        def pinned(references, name, value):
            return test_item_bootstrap_seed(store.db, references, name, value, expedition_seed)

        def equipped(references, name, value):
            return head_hunter_bootstrap_seed(store.db, references, name, value, pinned)

        def calendar(references, name, value):
            return kamazone.bootstrap_seed(references, name, value, equipped)

        def practice(references, name, value):
            return kamazone_practice.bootstrap_seed(references, name, value, calendar)

        def tetis_seed(references, name, value):
            return tetis_map_trial.bootstrap_seed(references, name, value, practice)

        def notice_seed(references, name, value):
            return selected_static_seed(
                references,
                name,
                value,
                tetis_seed,
                lambda refs: lobby_notice.selection(refs, store.db),
                lobby_notice.prepare,
            )

        def orbital_seed(references, name, value):
            return selected_static_seed(
                references,
                name,
                value,
                notice_seed,
                orbital_levels.bootstrap_selection,
                orbital_levels.prepare_selection,
            )

        def tower_seed(references, name, value):
            return selected_static_seed(
                references,
                name,
                value,
                orbital_seed,
                tower_levels.selection,
                tower_levels.prepare,
            )

        def calendar_seed(references, name, value):
            return meteor_calendar.bootstrap_seed(references, name, value, tower_seed)

        seed = experimental_static.bootstrap_seed(
            store.account, store.references, filename, body, calendar_seed
        )
        if route == "/static-data/get" and is_kr(store.references.client["version"]):
            seed = korean_wire_body(seed)
    except ValueError as exc:
        raise PacketError(str(exc)) from exc
    return Packet(packet_type=1, body_type=kind, sequence_id=request["sequence_id"], body=seed)
