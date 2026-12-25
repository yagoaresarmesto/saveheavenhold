# SPDX-License-Identifier: Apache-2.0
"""Seasonal Kama-ZONE event definitions, eligibility and seeded selection."""

import hashlib
import random
from functools import lru_cache

from . import kamazone
from . import kamazone_event_effects as effects
from .kamazone_event_state import continuations, valid_targets


@lru_cache(maxsize=2)
def catalog(source, season_id):
    mode = kamazone.mode_data(source, season_id)
    if any(
        not isinstance(mode.get(k), list)
        for k in ("SpecialEvents", "SpecialEventChoices", "Artifacts")
    ):
        raise ValueError("Missing preserved Kama-ZONE special-event definitions")
    season = kamazone.one(mode["Seasons"], "Id", season_id)
    if not isinstance(season.get("SpecialEvents"), list):
        raise ValueError("Missing seasonal Kama-ZONE special-event identities")
    events = {r["Id"]: r for r in mode["SpecialEvents"] if r["Id"] in season["SpecialEvents"]}
    choices = {r["Id"]: r for r in mode["SpecialEventChoices"] if r["EventId"] in events}
    randoms = {r["Id"]: r for r in mode.get("RandomConclusions", [])}
    artifacts = kamazone.artifact_specs(source, season_id)
    if len(events) != len(season["SpecialEvents"]) or any(
        not any(c["EventId"] == i for c in choices.values()) for i in events
    ):
        raise ValueError("Incomplete preserved Kama-ZONE event/choice catalog")
    excluded = set(season.get("ArtifactsException", []))
    return dict(
        events=events,
        choices=choices,
        randoms=randoms,
        artifacts=artifacts,
        curses=tuple(season.get("ArtifactsCurse", [])),
        lootable=tuple(
            i
            for i in season["Artifacts"]
            if i not in excluded
            and artifacts[i].get("Kind") == "Normal"
            and artifacts[i].get("Lootable") is True
        ),
    )


def condition(kind, args, value, owned):
    args = args or []
    inventory = effects.ids(value)
    if kind == "None":
        return True
    if kind == "Coin":
        return bool(args) and value["silver_coin"] >= args[0]
    if kind in ("ArtifactCount", "CurseCount"):
        return (
            bool(args) and len(inventory if kind == "ArtifactCount" else value["curses"]) >= args[0]
        )
    histories = {
        "Artifact": inventory,
        "Curse": value["curses"],
        "EventChoiceProgress": value["known_choices"],
        "EventProgress": value["known_events"],
        "RandomConclusion": value["known_random"],
    }
    if kind in histories:
        return bool(args) and set(args) <= set(histories[kind])
    if kind in ("ArtifactAny", "EventChoiceProgressAny", "EventProgressAny"):
        return bool(set(args).intersection(histories[kind.removesuffix("Any")]))
    return False


def random_candidates(row, data, value, owned):
    group = row["EffectValue1"]
    # Original random conclusions carry their own group/priority/conditions.
    candidates = [
        r
        for r in data["randoms"].values()
        if r["ConclusionId"] in group
        and condition(r["ConditionType"], r["ConditionValue"], value, owned)
    ]
    priority = max((r["Priority"] for r in candidates), default=None)
    return [r for r in candidates if r["Priority"] == priority and r["Weight"] > 0]


def supported(row, data, value, owned, depth=0):
    if depth > 1 or not condition(row["ConditionType"], row["ConditionValue"], value, owned):
        return False
    cost = 0
    for i in (1, 2, 3):
        kind, args = row["EffectType" + str(i)], row.get("EffectValue" + str(i)) or []
        if kind not in effects.SUPPORTED:
            return False
        if kind != "None" and not args:
            return False
        if kind == "ConcludeByWeight":
            candidates = random_candidates(dict(EffectValue1=args), data, value, owned)
            if not candidates or not all(
                supported(r, data, value, owned, depth + 1) for r in candidates
            ):
                return False
        if kind == "LoseCoin":
            cost += args[0]
        if kind == "GetArtifactByRarity" and not any(
            data["artifacts"][i].get("Rarity") in args for i in data["lootable"]
        ):
            return False
        if kind.startswith("GetArtifactById") and not set(args) <= data["artifacts"].keys():
            return False
        if kind == "GetCurseById" and not set(args) <= set(data["curses"]):
            return False
        if kind == "GetCurse" and not data["curses"]:
            return False
        if (
            kind.startswith("Progress")
            and args != [0]
            and (not valid_targets(args) or not set(args) <= data["events"].keys())
        ):
            return False
    return cost <= value["silver_coin"]


def rng_for(value, ident, purpose):
    return random.Random(
        hashlib.sha256(
            f"local-kamazone-event-v1:{value['season_id']}:{value['seed']}:{ident}:{purpose}".encode()
        ).digest()
    )


def available(data, value, owned):
    next_ids = {
        target: int(k)
        for scope, progress in value["event_progress"].items()
        for k, r in progress.items()
        for target in continuations(r, data, scope)
    }
    active = {
        int(k)
        for progress in value["event_progress"].values()
        for k, r in progress.items()
        if r["next"]
    }
    result = []
    for ident, event in sorted(data["events"].items()):
        floor = event["AppearFloor"]
        if (
            event["Hidden"]
            and ident not in next_ids
            or ident in active
            and ident not in next_ids
            or floor > value["floor"]
            or floor < 0
            and value["floor"] > -floor
            or event.get("Difficulty") is not None
            and value["difficulty"] not in event["Difficulty"]
        ):
            continue
        choices = [
            i
            for i, c in data["choices"].items()
            if c["EventId"] == ident and supported(c, data, value, owned)
        ]
        weight = event["WeightBase"] + (
            event["WeightAdd"]
            if condition(event["WeightConditionType"], event["WeightConditionValue"], value, owned)
            else 0
        )
        if choices and weight > 0:
            result.append((ident, next_ids.get(ident, ident), choices, weight))
    return result
