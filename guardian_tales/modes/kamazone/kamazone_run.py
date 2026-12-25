# SPDX-License-Identifier: Apache-2.0
"""Coordinate local Kama-ZONE run transitions, responses and atomic publication."""

import copy
import hashlib
import json
import secrets
from threading import Lock

from guardian_tales.core.atomic import atomic_write
from guardian_tales.teams.presets import GEAR_FIELDS

from . import (
    kamazone_aids,
    kamazone_battle,
    kamazone_event_effects,
    kamazone_events,
    kamazone_loot,
    kamazone_shelter,
    kamazone_shop,
)
from .kamazone_floors import COMBAT, ENTRY_TYPES, HP_SCALE, catalog, floor_nodes
from .kamazone_floors import NODE_TYPES as NODE_TYPES
from .kamazone_floors import PROBABILITIES as PROBABILITIES
from .kamazone_requests import (
    BATTLE,
    CHALLENGE,
    CONCLUDE,
    INFINITY,
    PRESET,
    SELECT,
    SET_PRESET,
    validate_request,
)
from .kamazone_requests import ROUTES as ROUTES
from .kamazone_requests import START as START
from .kamazone_run_state import STATE, initial_run, load, owner, run_file
from .kamazone_run_state import valid_formation as valid_formation
from .kamazone_run_state import valid_positions as valid_positions

_run_lock = Lock()


def matching(account, source, season_id):
    value = load(account.references, run_file(source, season_id))
    if value and value["season_id"] != season_id:
        value = load(account.references, f"kamazone_season_run_{season_id}.json")
    user_id, owned = owner(account)
    if (
        value is None
        or value["source_sha256"] != hashlib.sha256(source).hexdigest()
        or (value["season_id"], value["user_id"]) != (season_id, user_id)
    ):
        return None
    data = catalog(source, season_id, value["floor"])
    nodes = floor_nodes(source, season_id, value["seed"], value["floor"])
    if (
        value["difficulty"] not in data["tiers"]
        or value["current_node_id"] not in data["nodes"]
        or any(int(k) not in data["nodes"] for k in value["states"])
        or not set(value["characters"]) <= owned
        or value["stage_started"]
        and not value["active"]
        or value["battle_started"]
        and (not value["stage_started"] or not value["characters"] or value["formation"] is None)
        or not kamazone_battle.matches(value, owned, nodes)
        or not kamazone_shop.matches(value, source, season_id, nodes)
        or not kamazone_shelter.matches(value, source, season_id, nodes)
        or not kamazone_events.matches(value, source, season_id, nodes)
        or value["opening_aids"]
        and (
            not value["active"]
            or value["floor"] != 1
            or value["current_node_id"] != data["starting"]
        )
    ):
        raise ValueError("Local Kama-ZONE run no longer matches its owner or content")
    current = next(node for node in nodes if node["Id"] == value["current_node_id"])
    if value["battle_loot"] and value["battle_loot"] != kamazone_loot.offer(
        data["loot"], value, current
    ):
        raise ValueError("Kama-ZONE battle loot does not match its encounter")
    # Old servers finalized empty boss victories and stranded the active run.
    # Reopen only that terminal victory, without publishing during a read.
    if (
        value["active"]
        and current["Type"] == "Boss"
        and value["difficulty"] in data["next_tiers"]
        and value["states"].get(str(current["Id"])) in (3, 11)
        and value["last_result_hash"]
        and not value["last_loot_close"]
        and not value["battle_loot"]
        and value["monster_hps"].get(str(current["Id"])) == [0] * len(current["BattleMonsters"])
    ):
        choices = kamazone_loot.offer(data["loot"], value, current)
        if choices:
            value.update(battle_loot=choices, stage_started=True, pending_result=1)
            value["states"][str(current["Id"])] = 3
    kamazone_battle.finish_empty_victory(value, current)
    return value


def project(account, source, season_id, response):
    value = matching(account, source, season_id)
    if value is None:
        return response
    user = response["UserKamazonLand"]
    _, owned = owner(account)
    user.update(Characters=list(value["characters"]), Hps={str(i): HP_SCALE for i in sorted(owned)})
    if value["formation"] is not None:
        user["Formation"] = copy.deepcopy(value["formation"])
    if value["clear_records"]:
        records = [0] * (1 + max(int(k) for k in value["clear_records"]))
        for key, floor in value["clear_records"].items():
            records[int(key)] = floor
        user.update(
            ClearRecords=records,
            ClearRecordsInSeason=records[:],
            KamazonEventPoint=value["season_points"],
        )
        if max(records) > 8:
            user["InfinityRecordInSeason"] = max(records)
    if value["preset_members"]:
        # Older clients build combat units from User.Characters. Supply the
        # mode loadout with the same roster kept in UserKamazonLand.Characters.
        original = account.profile()["User"]
        members = {r["Id"]: r for r in value["preset_members"]}
        heroes = copy.deepcopy(original["Characters"])
        for hero in heroes:
            if hero["Id"] in members:
                for field in GEAR_FIELDS:
                    hero["Accessory1" if field == "Accessory" else field] = (
                        members[hero["Id"]].get(field) or None
                    )
        response["User"] = {"Id": original["Id"], "Cas": original["Cas"], "Characters": heroes}
    if value["active"] or value["states"]:
        nodes = copy.deepcopy(floor_nodes(source, season_id, value["seed"], value["floor"]))
        for node in nodes:
            node["State"] = value["states"].get(str(node["Id"]), 0)
        user.update(
            Difficulty=value["difficulty"],
            Nodes=nodes,
            Progress=dict(
                Floor=value["floor"],
                CurrentNodeId=value["current_node_id"],
                Concluded=not value["active"],
                **kamazone_aids.progress(value),
            ),
        )
        kamazone_battle.project(value, owned, user)
        kamazone_shop.project(value, user)
        kamazone_shelter.project(value, user)
        kamazone_events.project(value, user)
        if value["infinite"]:
            user["Progress"]["Infinitized"] = True
    return response


def handle(account, source, season_id, route, request, operation_id):
    # Two connections can operate on the same run. Serialize reading the old
    # choices, validating the request and atomically publishing its result.
    with _run_lock:
        return _handle(account, source, season_id, route, request, operation_id)


def _handle(account, source, season_id, route, request, operation_id):
    if not isinstance(operation_id, str) or not 1 <= len(operation_id) <= 160:
        raise ValueError("Invalid Kama-ZONE operation identity")
    previous = matching(account, source, season_id)
    floor = previous["floor"] if previous and route != CHALLENGE else 1
    data = catalog(source, season_id, floor)
    user_id, owned = owner(account)
    ids, preset_members = validate_request(account, route, request, previous, data, owned)
    if previous and operation_id in previous["seen_operations"]:
        return response_extras(route, request, previous)
    value = copy.deepcopy(previous) if previous else initial_run(source, season_id, user_id, data)
    if route == CHALLENGE:
        _challenge(value, account, source, season_id, data, request)
    elif route in (SELECT, PRESET, SET_PRESET):
        if value["battle_started"] or value["pending_result"] == 1:
            raise ValueError("Cannot change Kama-ZONE characters during an active stage")
        if route == SELECT:
            value["characters"] = list(ids)
            value["preset_members"] = [r for r in value["preset_members"] if r["Id"] in ids]
        else:
            value["characters"] = [r["Id"] for r in preset_members]
            value["preset_members"] = preset_members
    elif route == INFINITY:
        node_id = value["current_node_id"]
        if not value["infinite"]:
            if (
                value["difficulty"] != max(data["tiers"])
                or floor != data["infinity_floor"]
                or data["nodes"][node_id].get("NextNodeIds")
                or not value["states"].get(str(node_id), 0) & 2
            ):
                raise ValueError(
                    "Clear the final boss on the highest difficulty before entering infinity"
                )
            value["infinite"] = True
            if value["pending_result"] is None:
                next_floor(value, source, season_id)
    elif route == BATTLE:
        _start_battle(value, source, season_id, request)
    elif route in kamazone_battle.ROUTES:
        _report_battle(value, account, source, season_id, floor, data, route, request)
    elif route in kamazone_shop.ROUTES:
        kamazone_shop.handle(
            value,
            source,
            season_id,
            route,
            request,
            floor_nodes(source, season_id, value["seed"], floor),
        )
    elif route == kamazone_shelter.TAKE:
        kamazone_shelter.take(
            value,
            source,
            season_id,
            request,
            floor_nodes(source, season_id, value["seed"], value["floor"]),
        )
    elif route in kamazone_events.ROUTES:
        kamazone_events.handle(value, source, season_id, route, request, owned)
    elif route == kamazone_aids.PICK:
        kamazone_aids.pick(value, source, season_id, request, data["starting"])
    elif route == CONCLUDE:
        _conclude(value, account, source, season_id, data, request)
    else:
        _enter_stage(value, source, season_id, data, request, owned)
    _publish(value, account, source, season_id, operation_id)
    return response_extras(route, request, value)


def _challenge(value, account, source, season_id, data, request):
    if not (
        value["active"]
        and value["floor"] == 1
        and value["current_node_id"] == data["starting"]
        and value["difficulty"] == request["Difficulty"]
    ):
        value.update(
            floor=1,
            difficulty=request["Difficulty"],
            seed=secrets.randbits(63),
            active=True,
            stage_started=False,
            battle_started=False,
            current_node_id=data["starting"],
            states={str(data["starting"]): 8},
            infinite=False,
            shops={},
            **kamazone_battle.defaults(),
            **kamazone_shelter.defaults(),
        )
        floor_nodes(source, season_id, value["seed"], value["floor"])
        kamazone_events.reset(value)
        kamazone_aids.start(
            value, kamazone_aids.selected(account.references, source, season_id), source
        )


def _start_battle(value, source, season_id, request):
    if not value["stage_started"] or request["NodeId"] != value["current_node_id"]:
        raise ValueError("Enter the selected Kama-ZONE node before loading its battle")
    if not value["characters"]:
        raise ValueError("Select a Kama-ZONE party before loading combat")
    node = next(
        n
        for n in floor_nodes(source, season_id, value["seed"], value["floor"])
        if n["Id"] == request["NodeId"]
    )
    if node["Type"] not in COMBAT or not node["BattleMonsters"]:
        raise ValueError("Only a Kama-ZONE combat node can load a battle")
    if value["pending_result"] == 1 or any(
        value["hps"].get(str(i), HP_SCALE) == 0 for i in value["characters"]
    ):
        raise ValueError("Close the cleared battle or select surviving Kama-ZONE heroes")
    # BeforeLoad sends Formation.Positions, not the Formation model itself.
    # The shared singleton and local state still require the model object.
    value["formation"] = dict(
        Id=(value["formation"] or {}).get("Id", 0), Positions=list(request["Formation"])
    )
    value["battle_started"] = True
    value["states"][str(request["NodeId"])] = 1
    value.update(pending_result=None, last_result_hash=None)


def _report_battle(value, account, source, season_id, floor, data, route, request):
    count = value["battle_count"]
    nodes = floor_nodes(source, season_id, value["seed"], floor)
    settled_victory = kamazone_battle.apply(
        value, route, request, nodes, data["loot"], source, account.references
    )
    if settled_victory and not data["nodes"][request["NodeId"]].get("NextNodeIds"):
        key = str(value["difficulty"])
        best = value["clear_records"].get(key, 0)
        tier = data["tiers"][value["difficulty"]]
        if floor <= (data["infinity_floor"] or floor):
            value["season_points"] += tier.get("SeasonPoint", 0)
            if floor > best:
                value["season_points"] += tier.get("SeasonPointSpecial", 0)
        value["clear_records"][key] = max(best, floor)
        if value["difficulty"] in data["next_tiers"] or value["infinite"]:
            next_floor(value, source, season_id)
    if value["battle_count"] != count:
        kamazone_event_effects.tick(value, "Battle")


def _conclude(value, account, source, season_id, data, request):
    keep_id = request["keepingArtifactId"]
    if value["active"]:
        if (
            (value["floor"] == 1 and value["current_node_id"] == data["starting"])
            or value["battle_started"]
            or value["pending_result"] == 1
        ):
            raise ValueError("Leave the starting position and resolve combat/loot before finishing")
        bonuses = (
            kamazone_aids.selected(account.references, source, season_id)
            if keep_id is not None
            else {}
        )
        kamazone_aids.keep(value, keep_id, source, bonuses)
        value.update(active=False, stage_started=False, battle_started=False, pending_result=None)
    elif keep_id != value["keeping_artifact_id"]:
        raise ValueError("This challenge already ended with a different artifact selection")


def _enter_stage(value, source, season_id, data, request, owned):
    ident, current = request["NodeId"], value["current_node_id"]
    if ident != current and ident in (data["nodes"][current].get("NextNodeIds") or []):
        kamazone_shelter.skip(value, current, source)
    # The APK opens the node first. EnterStage then initializes PartyInfo,
    # sends select-characters, and finally calls start-battle from BeforeLoad.
    if value["pending_result"] == 1:
        raise ValueError("Close the cleared Kama-ZONE battle before moving")
    if value["stage_started"] and ident != current:
        raise ValueError("Finish the active Kama-ZONE stage before moving")
    if not value["stage_started"]:
        retry = ident == current and value["states"].get(str(current), 0) & 4
        retry = retry or (
            ident == current
            and str(current) in value["shelters"]
            and value["shelters"][str(current)]["choice"] is None
        )
        advance = (
            current == data["starting"] or value["states"].get(str(current), 0) & 2
        ) and ident in (data["nodes"][current].get("NextNodeIds") or [])
        if not retry and not advance:
            raise ValueError("The Kama-ZONE node is not connected to a cleared position")
    nodes = floor_nodes(source, season_id, value["seed"], value["floor"])
    node = next((r for r in nodes if r["Id"] == ident), None)
    if (
        node is None
        or node["Type"] not in ENTRY_TYPES
        or node["Type"] in COMBAT
        and not node["BattleMonsters"]
    ):
        raise ValueError("This Kama-ZONE node requires an unimplemented special-event handler")
    if node["Type"] == "Shop":
        kamazone_shop.open_shop(value, source, season_id, node)
    value["opening_aids"] = {}
    value["current_node_id"] = ident
    value["stage_started"] = True
    value["states"][str(ident)] = 1
    if node["Type"] == "Shelter":
        new_visit = str(ident) not in value["shelters"]
        kamazone_shelter.open_shelter(value, source, season_id, node)
        if new_visit:
            kamazone_event_effects.tick(value, "Shelter")
    if node["Type"] == "Special":
        kamazone_events.open_event(value, source, season_id, node, owned)
    value.update(pending_result=None, last_result_hash=None)


def _publish(value, account, source, season_id, operation_id):
    value["seen_operations"] = (value["seen_operations"] + [operation_id])[-64:]
    encoded = json.dumps(value, indent=2).encode() + b"\n"
    if not kamazone_events.valid(value) or len(encoded) > 32768:
        raise ValueError("Local Kama-ZONE event state exceeds its bounded format")
    filename = run_file(source, season_id)
    if filename == STATE:
        old = load(account.references)
        if old is not None and old["season_id"] != season_id:
            atomic_write(
                account.references.directory / f"kamazone_season_run_{old['season_id']}.json",
                json.dumps(old).encode(),
            )
    atomic_write(account.references.directory / filename, encoded)


def next_floor(value, source, season_id):
    floor = value["floor"] + 1
    starting = catalog(source, season_id, floor)["starting"]
    floor_nodes(source, season_id, value["seed"], floor)
    value.update(
        floor=floor,
        current_node_id=starting,
        states={str(starting): 8},
        monster_hps={},
        shops={},
        shelters={},
        events={},
        last_result_hash=None,
        pending_result=None,
        stage_started=False,
    )


def response_extras(route, request, value):
    return (
        kamazone_battle.response(route, request, value)
        | kamazone_shop.response(route)
        | kamazone_shelter.response(route)
        | kamazone_events.response(route)
    )
