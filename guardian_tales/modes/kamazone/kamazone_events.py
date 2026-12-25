# SPDX-License-Identifier: Apache-2.0
"""Seeded seasonal special events, persistent story threads and local choices."""

import copy
import hashlib
import json

from guardian_tales.core.validation import integer

from . import kamazone, kamazone_silver
from . import kamazone_event_effects as effects
from .kamazone_event_catalog import available, catalog, random_candidates, rng_for, supported
from .kamazone_event_catalog import condition as condition
from .kamazone_event_state import continuations
from .kamazone_event_state import defaults as defaults
from .kamazone_event_state import identifier as identifier
from .kamazone_event_state import reset as reset
from .kamazone_event_state import sequence as sequence
from .kamazone_event_state import upgrade as upgrade
from .kamazone_event_state import valid as valid
from .kamazone_event_state import valid_targets as valid_targets

CHOOSE = "/kamazonland/choice-special-event"
CLOSE = "/kamazonland/close-special-event"
ROUTES = (CHOOSE, CLOSE)


def matches(value, source, season_id, nodes):
    if (
        value["artifacts"]
        and not set(effects.ids(value)) <= kamazone.artifact_specs(source, season_id).keys()
    ):
        return False
    if not any(
        value[k] for k in ("events", "known_events", "known_choices", "known_random")
    ) and not any(value["event_progress"].values()):
        return True
    data = catalog(source, season_id)
    by_id = {n["Id"]: n for n in nodes}
    if (
        not set(value["known_events"]) <= data["events"].keys()
        or not set(value["known_choices"]) <= data["choices"].keys()
        or not set(value["known_random"]) <= data["randoms"].keys()
    ):
        return False
    for scope, progress in value["event_progress"].items():
        if any(
            int(k) not in data["events"]
            or not set(continuations(r, data, scope)) <= data["events"].keys()
            or not set(r["choices"]) <= data["choices"].keys()
            for k, r in progress.items()
        ):
            return False
    for key, row in value["events"].items():
        if (
            int(key) not in by_id
            or by_id[int(key)]["Type"] != "Special"
            or row["event_id"] not in data["events"]
            or row["root"] not in data["events"]
            or any(
                i not in data["choices"] or data["choices"][i]["EventId"] != row["event_id"]
                for i in row["choices"]
            )
            or not set(row["pending_artifacts"]) <= data["artifacts"].keys()
            or not set(row["pending_curses"]) <= set(data["curses"])
            or row["random_id"] is not None
            and row["random_id"] not in data["randoms"]
        ):
            return False
    return True


def open_event(value, source, season_id, node, owned):
    key = str(node["Id"])
    if key not in value["events"]:
        data = catalog(source, season_id)
        pool = available(data, value, owned)
        if not pool:
            raise ValueError("No supported seasonal special event is currently eligible")
        ident, root, choices, _ = rng_for(value, node["Id"], "event").choices(
            pool, [r[3] for r in pool]
        )[0]
        value["events"][key] = dict(
            event_id=ident,
            root=root,
            choices=choices,
            choice_id=None,
            random_id=None,
            results=[],
            pending_artifacts=[],
            pending_curses=[],
            closed=False,
            close_hash=None,
        )
        value["known_events"] = sorted(set(value["known_events"]) | {ident})
    visit = value["events"][key]
    value["states"][key] = 11 if visit["closed"] else 9 if visit["choice_id"] is not None else 1
    value["stage_started"] = not visit["closed"]


def validate(route, request):
    fields = (
        {"NodeId", "ChoiceId"}
        if route == CHOOSE
        else {
            "NodeId",
            "LootArtifactIds",
            "DiscardArtifactIndices",
            "LootCurseIds",
            "DiscardCurseIndices",
        }
    )
    if (
        not isinstance(request, dict)
        or "NodeId" not in request
        or not set(request) <= fields
        or not integer(request["NodeId"], minimum=1)
        or route == CHOOSE
        and (set(request) != fields or not integer(request["ChoiceId"], minimum=1))
        or route == CLOSE
        and any(not effects.nullable_list(v) for k, v in request.items() if k != "NodeId")
    ):
        raise ValueError("Invalid native Kama-ZONE special-event choice/closing request")


def handle(value, source, season_id, route, request, owned):
    ident = request["NodeId"]
    visit = value["events"].get(str(ident))
    if (
        not value["active"]
        or value["current_node_id"] != ident
        or visit is None
        or value["battle_started"]
        or value["pending_result"] is not None
    ):
        raise ValueError("Open the current Kama-ZONE special event before choosing/closing it")
    if route == CLOSE:
        if visit["choice_id"] is None:
            raise ValueError("Choose a special-event option before confirming its result")
        normalized = {"NodeId": ident}
        for suffix, count in (
            ("Artifact", len(visit["pending_artifacts"])),
            ("Curse", len(visit["pending_curses"])),
        ):
            for field in ("Loot" + suffix + "Ids", "Discard" + suffix + "Indices"):
                normalized[field] = [None] * count if request.get(field) is None else request[field]
        fingerprint = hashlib.sha256(
            json.dumps(
                normalized,
                sort_keys=True,
            ).encode()
        ).hexdigest()
        if visit["closed"]:
            if visit["close_hash"] != fingerprint:
                raise ValueError("This special-event result was already closed differently")
            return
        kamazone_silver.charge_clear(value, source)
        effects.grant(value, visit, request)
        visit.update(closed=True, close_hash=fingerprint)
        value["states"][str(ident)] = 11
        value["stage_started"] = False
        return
    choice_id = request["ChoiceId"]
    if visit["choice_id"] is not None:
        if visit["choice_id"] != choice_id:
            raise ValueError("This special event already has a different chosen option")
        return
    data = catalog(source, season_id)
    row = data["choices"].get(choice_id)
    if choice_id not in visit["choices"] or row is None or not supported(row, data, value, owned):
        raise ValueError("This seasonal event choice is unavailable or not implemented")
    rng = rng_for(value, ident, "choice:" + str(choice_id))
    visit["choice_id"] = choice_id
    for scope in value["event_progress"].values():
        if str(visit["root"]) in scope:
            scope[str(visit["root"])]["choices"].append(choice_id)
    pending = [(row["EffectType" + str(i)], row.get("EffectValue" + str(i))) for i in (1, 2, 3)]
    while pending:
        kind, args = pending.pop(0)
        if kind == "ConcludeByWeight":
            rows = random_candidates(dict(EffectValue1=args), data, value, owned)
            chosen = rng.choices(rows, [r["Weight"] for r in rows])[0]
            visit["random_id"] = chosen["Id"]
            value["known_random"] = sorted(set(value["known_random"]) | {chosen["Id"]})
            visit["results"].append(effects.result(kind, values=[chosen["Id"]]))
            pending[0:0] = [
                (chosen["EffectType" + str(i)], chosen.get("EffectValue" + str(i)))
                for i in (1, 2, 3)
            ]
        elif kind.startswith("ProgressIn"):
            key = str(visit["root"])
            history = []
            for progress in value["event_progress"].values():
                history.extend(progress.pop(key, {}).get("choices", []))
            history = list(dict.fromkeys([*history, choice_id]))
            scope = "season" if kind == "ProgressInSeason" else "challenge"
            value["event_progress"][scope][key] = dict(
                next=args[0] if len(args) == 1 else list(args), choices=history
            )
        else:
            visit["results"].append(effects.apply(value, data, kind, args, owned, rng, visit))
    value["states"][str(ident)] = 9
    value["known_choices"] = sorted(set(value["known_choices"]) | {choice_id})


def project(value, user):
    user.update(
        SilverCoin=value["silver_coin"],
        Artifacts=copy.deepcopy(value["artifacts"]),
        KnownEvents=list(value["known_events"]),
        KnownChoices=list(value["known_choices"]),
        KnownRandomConclusions=list(value["known_random"]),
    )
    for scope, field in (("season", "ProgressInSeason"), ("challenge", "ProgressInChallenge")):
        user[field] = {
            key: list(row["choices"]) for key, row in value["event_progress"][scope].items()
        }
    for node in user["Nodes"]:
        row = value["events"].get(str(node["Id"]))
        if row is not None:
            # Native EnterNode selects the true entry to resume its conclusion.
            # False means unchosen, not an unavailable/disabled choice.
            node["SpecialEventChoices"] = {str(i): i == row["choice_id"] for i in row["choices"]}
            node["ChoiceEffectResults"] = copy.deepcopy(row["results"])


def response(route):
    return {"ChoiceEffectResults": [], "AddedItems": []} if route == CLOSE else {}
