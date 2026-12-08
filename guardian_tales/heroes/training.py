# SPDX-License-Identifier: Apache-2.0
"""Catalog-driven training, with request receipts independent of experience costs."""

import json

from guardian_tales.campaigns.campaign import FIRST_STAGE_ID, STAGE_CLEARED

from .characters import hero_transaction
from .imported_training import hero_cap, integer, story_cap


def load_catalog(references):
    catalog = references.optional_catalog("training_catalog.json", 1024 * 1024)
    if catalog is None:
        return None
    levels, caps = catalog.get("experience_by_level"), catalog.get("caps")
    if (
        not isinstance(levels, list)
        or not 2 <= len(levels) <= 1000
        or any(not integer(v) for v in levels)
        or levels[0] != 0
        or any(a >= b for a, b in zip(levels, levels[1:]))
        or not isinstance(caps, list)
        or not 1 <= len(caps) <= 1000
        or any(
            not isinstance(c, dict)
            or set(c) != {"opened_stage_id", "max_level"}
            or not integer(c["opened_stage_id"])
            or not integer(c["max_level"], 1, len(levels))
            for c in caps
        )
    ):
        raise ValueError("Invalid external training catalog")
    # Only the matching installed stock tables can expand the old knight-only rule.
    forms = references.generated_catalog("imported_training_catalog.json")
    native_caps = bool(forms and caps == forms["caps"] and levels == forms["experience_by_level"])
    return {"experience_by_level": levels, "caps": caps, "forms": forms, "native_caps": native_caps}


def level_cap(policy, base_cap, hero):
    """Return the maximum displayed level for an eligible owned form."""
    spec = hero.get("CharacterId")
    forms = policy["forms"]
    if forms is None:
        return (
            base_cap
            if spec in (1, 2) and not (hero.get("LimitBreaks") or hero.get("BlessLevel"))
            else 0
        )
    if (
        not integer(spec, 1)
        or spec not in forms["character_ids"]
        or not integer(hero.get("LimitBreaks", 0), 0, forms["max_limit_breaks"])
        or not integer(hero.get("BlessLevel", 0), 0, forms["max_bless_level"])
    ):
        return 0
    # Stock caps use the native zero-based level; older custom policies use displayed levels.
    return min(
        hero_cap(forms, base_cap, hero) + policy["native_caps"], len(policy["experience_by_level"])
    )


def train_characters(account, request, operation_id, catalog, *, free=False):
    if (
        not isinstance(request, dict)
        or set(request) != {"Experiences"}
        or not isinstance(request["Experiences"], dict)
        or not 1 <= len(request["Experiences"]) <= 32
        or any(
            not isinstance(key, str)
            or not key.isascii()
            or not key.isdecimal()
            or key.startswith("0")
            or len(key) > 10
            or type(value) is not int
            or not 0 < value <= 0x7FFFFFFF
            for key, value in request["Experiences"].items()
        )
        or not isinstance(operation_id, str)
        or not 1 <= len(operation_id) <= 128
    ):
        raise ValueError("Invalid character training request or request identity")
    profile = account.profile()
    user, progress, record = profile["User"], profile["UserProgress"], profile["UserRecord"]
    if (
        account.needs_prologue()
        or not progress["StageStates"].get(str(FIRST_STAGE_ID), 0) & STAGE_CLEARED
    ):
        raise ValueError("Complete Inn before training characters")
    characters = {str(c["Id"]): c for c in user["Characters"]}
    changes = request["Experiences"]
    base_cap = story_cap(catalog, progress)
    if len(characters) != len(user["Characters"]) or any(key not in characters for key in changes):
        raise ValueError("Training requires unambiguous owned characters")
    caps = {key: level_cap(catalog, base_cap, characters[key]) for key in changes}
    if any(not caps[key] or not integer(characters[key].get("Experience")) for key in changes):
        raise ValueError("Training requires owned catalog heroes with valid state")
    canonical = json.dumps(changes, sort_keys=True, separators=(",", ":"))
    receipt = account.db.execute(
        "SELECT request,targets FROM character_training_requests WHERE operation_id=?",
        (operation_id,),
    ).fetchone()
    if receipt:
        if receipt[0] != canonical or any(
            key not in characters or characters[key]["Experience"] < target
            for key, target in json.loads(receipt[1]).items()
        ):
            raise ValueError("Training request identity conflicts with its saved receipt")
        return {"User": user, "UserRecord": record}

    targets = {key: characters[key]["Experience"] + delta for key, delta in changes.items()}
    levels = catalog["experience_by_level"]
    if any(target not in levels[1 : caps[key]] for key, target in targets.items()):
        # Recover older cost-only tutorial receipts and a completed request after
        # a fresh client session, but never treat a valid new level-up as a retry.
        previous = account.db.execute(
            "SELECT targets FROM character_training_requests WHERE request=?", (canonical,)
        ).fetchall()
        legacy = (
            changes == {"1": 37}
            and characters["1"]["CharacterId"] in (1, 2)
            and account.db.execute(
                "SELECT experience FROM first_knight_training WHERE character_id=1"
            ).fetchone()
            == (37,)
            and characters["1"]["Experience"] >= 37
        )
        if legacy or any(
            all(characters[key]["Experience"] >= value for key, value in json.loads(r[0]).items())
            for r in previous
        ):
            return {"User": user, "UserRecord": record}
        raise ValueError("Training must reach a catalog level within the saved story cap")
    spent = sum(changes.values())
    if not free:
        experience = next(a for a in user["Assets"] if a["Id"] == 70004)
        if spent > experience["Amount"]:
            raise ValueError("Insufficient experience for character training")
        experience["Amount"] -= spent
    for key, target in targets.items():
        characters[key]["Experience"] = target
    record["AddCharacterExperienceAmount"] += spent
    record["Cas"] += 1
    user["Cas"] += 1
    with hero_transaction(account.db):
        account.db.execute(
            "INSERT INTO character_training_requests VALUES(?,?,?)",
            (operation_id, canonical, json.dumps(targets, sort_keys=True)),
        )
        knight = characters.get("1")
        if knight and knight["CharacterId"] in (1, 2) and knight["Experience"] >= 37:
            account.db.execute("INSERT OR IGNORE INTO first_knight_training VALUES(1,37)")
        account.db.execute(
            "UPDATE local_account SET profile=? WHERE id=1",
            (json.dumps(profile, separators=(",", ":")),),
        )
    return {"User": user, "UserRecord": record}
