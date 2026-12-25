# SPDX-License-Identifier: Apache-2.0
"""Native Kama-ZONE routes and request validation before receipt lookup."""

from guardian_tales.core.validation import integer
from guardian_tales.teams.presets import GEAR_FIELDS, owned_party_preset, validate_members

from . import (
    kamazone_aids,
    kamazone_battle,
    kamazone_events,
    kamazone_shelter,
    kamazone_shop,
)
from .kamazone_run_state import valid_positions

CHALLENGE = "/kamazonland/challenge"
SELECT = "/kamazonland/select-characters"
START = "/kamazonland/start-stage"
BATTLE = "/kamazonland/start-battle"
CONCLUDE = "/kamazonland/conclude"
INFINITY = "/kamazonland/infinitize"
PRESET = "/kamazonland/apply-preset"
SET_PRESET = "/kamazonland/apply-set-preset"
ROUTES = (
    CHALLENGE,
    SELECT,
    START,
    BATTLE,
    CONCLUDE,
    INFINITY,
    PRESET,
    SET_PRESET,
    kamazone_aids.PICK,
    *kamazone_battle.ROUTES,
    *kamazone_events.ROUTES,
    *kamazone_shop.ROUTES,
    kamazone_shelter.TAKE,
)


def validate_request(account, route, request, previous, data, owned):
    """Return the validated character IDs or preset members for party changes."""
    ids = preset_members = None
    if route == CHALLENGE:
        if (
            not isinstance(request, dict)
            or set(request) != {"Difficulty"}
            or (
                not integer(request["Difficulty"], minimum=1)
                or request["Difficulty"] not in data["tiers"]
            )
        ):
            raise ValueError(
                "Select a preserved Kama-ZONE difficulty from 1 to " + str(max(data["tiers"]))
            )
    elif route in (PRESET, SET_PRESET):
        key = "PresetId" if route == PRESET else "PartyPreset"
        if not isinstance(request, dict) or set(request) != {key}:
            raise ValueError("Select a Kama-ZONE party preset")
        if route == PRESET:
            if not integer(request[key], minimum=1):
                raise ValueError("Invalid Kama-ZONE preset ID")
            preset = owned_party_preset(account.db, account.profile(), request[key])
        else:
            preset = request[key]
        if not isinstance(preset, dict) or not isinstance(preset.get("Characters"), list):
            raise ValueError("Invalid Kama-ZONE preset characters")
        preset_members = [r for r in preset["Characters"] if r is not None]
        validate_members(account.profile(), preset_members)
        preset_members = [{k: r[k] for k in ("Id", *GEAR_FIELDS) if k in r} for r in preset_members]
    elif route == INFINITY:
        if request not in (None, {}) or not previous or not previous["active"]:
            raise ValueError("Enter infinity from a completed Kama-ZONE challenge")
    elif route == SELECT:
        ids = request.get("CharacterIds") if isinstance(request, dict) else None
        if (
            not isinstance(request, dict)
            or set(request) != {"CharacterIds"}
            or not isinstance(ids, list)
            or not 1 <= len(ids) <= 4
            or any(not integer(i, minimum=1) or i not in owned for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Select one to four distinct owned Kama-ZONE characters")
    elif route in (START, BATTLE):
        if (
            not isinstance(request, dict)
            or set(request) != ({"NodeId"} if route == START else {"NodeId", "Formation"})
            or not integer(request["NodeId"], minimum=1)
            or route == BATTLE
            and not valid_positions(request["Formation"])
        ):
            raise ValueError(
                "Kama-ZONE battle entry requires a node ID and four formation positions"
                if route == BATTLE
                else "Kama-ZONE stage entry requires a node ID"
            )
        if previous is None or not previous["active"]:
            raise ValueError("Start a Kama-ZONE challenge before entering a node")
    elif route in kamazone_battle.ROUTES:
        kamazone_battle.validate(route, request)
        if previous is None or not previous["active"]:
            raise ValueError("Start a Kama-ZONE challenge before reporting combat")
    elif route in kamazone_shop.ROUTES:
        if previous is None:
            raise ValueError("Open a Kama-ZONE shop first")
        # Validate before checking receipts as with the other native operations.
        kamazone_shop.validate(route, request)
    elif route == kamazone_shelter.TAKE:
        kamazone_shelter.validate(request)
        if previous is None:
            raise ValueError("Open a Kama-ZONE shelter before choosing an action")
    elif route == CONCLUDE:
        # Native Finish Challenge sends this nullable, lower-camel-case field.
        if (
            not isinstance(request, dict)
            or set(request) != {"keepingArtifactId"}
            or (
                request["keepingArtifactId"] is not None
                and not integer(request["keepingArtifactId"], minimum=1)
            )
        ):
            raise ValueError("Kama-ZONE finish requires a nullable, positive keepingArtifactId")
        if previous is None or not previous["states"]:
            raise ValueError("Start a Kama-ZONE challenge before finishing it")
    elif route == kamazone_aids.PICK:
        kamazone_aids.validate_pick(request)
        if previous is None:
            raise ValueError("Start a Kama-ZONE challenge before selecting an aid")
    elif route in kamazone_events.ROUTES:
        kamazone_events.validate(route, request)
        if previous is None:
            raise ValueError("Open a Kama-ZONE special event before choosing/closing it")
    else:
        raise ValueError("Unsupported local Kama-ZONE run operation")
    return ids, preset_members
