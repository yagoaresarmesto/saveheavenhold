# SPDX-License-Identifier: Apache-2.0
"""Saved Kama-ZONE special events, story continuations and legacy run validation."""

from guardian_tales.core.validation import integer

from . import kamazone_event_effects as effects


def defaults():
    return dict(
        events={},
        event_progress=dict(season={}, challenge={}),
        artifacts=[],
        silver_coin=0,
        known_events=[],
        known_choices=[],
        known_random=[],
    )


def upgrade(value):
    return dict(defaults(), **value) if isinstance(value, dict) else value


def reset(value):
    # Story memories and season threads survive a new challenge. Equipment, HP,
    # coins and challenge threads belong only to the explicitly replaced run.
    value.update(events={}, artifacts=[], silver_coin=0)
    value["event_progress"]["challenge"] = {}


def sequence(items, maximum=1024, nullable=False):
    return (
        isinstance(items, list)
        and len(items) <= maximum
        and all(
            (nullable and i is None) or integer(i, minimum=1, maximum=0x7FFFFFFF) for i in items
        )
    )


def valid_targets(ids):
    return sequence(ids, 128) and bool(ids) and len(ids) == len(set(ids))


def continuations(row, data, scope):
    target = row["next"]
    if isinstance(target, list):
        return target
    if not target:
        return []
    # Older files stored only the first target. Recover the other targets if
    # the last recorded choice directly identifies the same transition.
    if row["choices"]:
        choice = data["choices"].get(row["choices"][-1], {})
        effect = "ProgressInSeason" if scope == "season" else "ProgressInChallenge"
        for i in range(3, 0, -1):
            args = choice.get(f"EffectValue{i}")
            if choice.get(f"EffectType{i}") == effect and valid_targets(args) and args[0] == target:
                return args
    return [target]


def identifier(key):
    return (
        key.isascii() and key.isdecimal() and str(int(key)) == key and integer(int(key), minimum=1)
    )


def valid(value):
    if (
        not integer(value["silver_coin"], maximum=0x7FFFFFFF)
        or not isinstance(value["artifacts"], list)
        or len(value["artifacts"]) > effects.LIMIT
        or any(
            not isinstance(r, dict)
            or set(r) != {"Id", "Shelter", "Battle", "EliminateArtifact"}
            or not integer(r["Id"], minimum=1)
            or any(
                not integer(r[k], maximum=0x7FFFFFFF)
                for k in ("Shelter", "Battle", "EliminateArtifact")
            )
            for r in value["artifacts"]
        )
        or any(
            not sequence(value[k]) or len(set(value[k])) != len(value[k])
            for k in ("known_events", "known_choices", "known_random")
        )
        or not isinstance(value["event_progress"], dict)
        or set(value["event_progress"]) != {"season", "challenge"}
        or not isinstance(value["events"], dict)
        or len(value["events"]) > 128
    ):
        return False
    for progress in value["event_progress"].values():
        if not isinstance(progress, dict) or len(progress) > 128:
            return False
        for key, row in progress.items():
            if (
                not identifier(key)
                or not isinstance(row, dict)
                or set(row) != {"next", "choices"}
                or (not integer(row["next"]) and not valid_targets(row["next"]))
                or not sequence(row["choices"], 512)
            ):
                return False
    for key, row in value["events"].items():
        if (
            not identifier(key)
            or not isinstance(row, dict)
            or set(row)
            != {
                "event_id",
                "root",
                "choices",
                "choice_id",
                "random_id",
                "results",
                "pending_artifacts",
                "pending_curses",
                "closed",
                "close_hash",
            }
            or any(not integer(row[k], minimum=1) for k in ("event_id", "root"))
            or not sequence(row["choices"], 32)
            or not row["choices"]
            or len(set(row["choices"])) != len(row["choices"])
            or row["choice_id"] is not None
            and (not integer(row["choice_id"], minimum=1) or row["choice_id"] not in row["choices"])
            or row["random_id"] is not None
            and not integer(row["random_id"], minimum=1)
            or not sequence(row["pending_artifacts"], 24)
            or not sequence(row["pending_curses"], 24)
            or type(row["closed"]) is not bool
            or row["closed"]
            and row["choice_id"] is None
            or row["close_hash"] is not None
            and (
                not isinstance(row["close_hash"], str)
                or len(row["close_hash"]) != 64
                or any(c not in "0123456789abcdef" for c in row["close_hash"])
            )
            or not isinstance(row["results"], list)
            or len(row["results"]) > 8
        ):
            return False
        for r in row["results"]:
            if (
                not isinstance(r, dict)
                or set(r) != {"Type", "Targets", "Values"}
                or not isinstance(r["Type"], str)
                or r["Type"] not in effects.SUPPORTED
                or not sequence(r["Targets"], 1024)
                or not isinstance(r["Values"], list)
                or len(r["Values"]) > 1024
                or any(not integer(i, maximum=0x7FFFFFFF) for i in r["Values"])
            ):
                return False
    return True
