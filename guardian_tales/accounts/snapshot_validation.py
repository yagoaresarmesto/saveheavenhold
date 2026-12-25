# SPDX-License-Identifier: Apache-2.0
"""Validate the original European 3.57.0 account snapshot format before import."""

import base64
import json
import math
import re

from guardian_tales.content.reference import TEMPLATES

from .snapshot_routes import STARTUP_READS

FORMAT = "guardian-tales-account-snapshot"
CLIENT = {"version": "3.57.0", "version_code": 431, "region": "eu"}


def _private_field(key):
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return any(
        part in normalized
        for part in ("token", "password", "secret", "linkcode", "authorization", "cookie")
    ) or normalized in {
        "myuserkey",
        "sessionkey",
        "auth",
        "authentication",
        "email",
        "emailaddress",
        "phone",
        "phonenumber",
        "deviceid",
        "advertisingid",
        "signature",
    }


def _check_tree(value, depth=0):
    if depth > 64:
        raise ValueError("Snapshot nesting exceeds the supported limit")
    if isinstance(value, dict):
        for key, item in value.items():
            if _private_field(key):
                raise ValueError("Snapshot contains an excluded authentication or contact field")
            _check_tree(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_tree(item, depth + 1)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Snapshot contains a non-finite number")


def _integer(value, label, minimum=0):
    if type(value) is not int or not minimum <= value <= 0x7FFFFFFFFFFFFFFF:
        raise ValueError("Invalid snapshot " + label)
    return value


def _rows(value, label):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError("Invalid snapshot " + label)
    ids = [_integer(row.get("Id"), label + " identifier", 1) for row in value]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate snapshot " + label + " identifiers")
    return set(ids)


def validate_snapshot(value):
    if not isinstance(value, dict) or value.get("format") != FORMAT:
        raise ValueError("Unsupported account snapshot format")
    if type(value.get("format_version")) is not int or value["format_version"] != 1:
        raise ValueError("Unsupported account snapshot version")
    if value.get("client") != CLIENT or type(value["client"].get("version_code")) is not int:
        raise ValueError("Snapshot must match the 3.57.0 European Android client")
    _check_tree(value)
    template = json.loads((TEMPLATES / "new_guest_profile.json").read_text())
    profile = value.get("profile")
    user_id = _validate_profile(profile, template)
    _validate_startup_reads(value.get("startup_reads"), user_id)
    _validate_stage_progresses(value.get("stage_progresses"))
    return value


def _validate_profile(profile, template):
    if not isinstance(profile, dict) or set(profile) != set(template):
        raise ValueError("Snapshot must contain every expected profile section")
    for key, section in profile.items():
        if not isinstance(section, dict) and not (key == "GuildMember" and section is None):
            raise ValueError("Invalid snapshot profile section")
        if isinstance(template[key], dict) and not set(template[key]).issubset(section):
            raise ValueError("Snapshot profile section is incomplete")
    user = profile["User"]
    user_id = _integer(user.get("Id"), "account identifier", 1)
    if not isinstance(user.get("Name"), str) or not user["Name"]:
        raise ValueError("Snapshot must contain an existing character name")
    for section in profile.values():
        if isinstance(section, dict) and "UserId" in section:
            if type(section["UserId"]) is not int or section["UserId"] != user_id:
                raise ValueError("Snapshot profile identifiers do not agree")
    character_ids = _rows(user.get("Characters"), "character")
    if not character_ids:
        raise ValueError("Snapshot must contain a completed-prologue character roster")
    for hero in user["Characters"]:
        _integer(hero.get("CharacterId"), "character specification", 1)
        _integer(hero.get("Experience"), "character experience")
    assets = user.get("Assets")
    if not isinstance(assets, list) or any(not isinstance(asset, dict) for asset in assets):
        raise ValueError("Invalid snapshot asset list")
    asset_ids = set()
    for asset in assets:
        asset_id = _integer(asset.get("Id"), "asset specification", 1)
        if asset_id in asset_ids:
            raise ValueError("Duplicate snapshot asset specifications")
        asset_ids.add(asset_id)
        _integer(asset.get("Amount"), "asset amount")
        # Preserve observed signed counters; their mutation rules are separate
        # from importing an unchanged account snapshot.
        _integer(asset.get("Spent"), "asset spending", -(1 << 63))
    item_ids = set()
    for key in ("ItemWeapons", "ItemStackables", "ItemMiscs"):
        ids = _rows(user.get(key), "inventory")
        if item_ids.intersection(ids):
            raise ValueError("Snapshot inventory identifiers overlap")
        item_ids.update(ids)
        for item in user[key]:
            _integer(item.get("ItemId"), "item specification", 1)
            _integer(item.get("Amount"), "item amount")
    if _integer(user.get("CharacterIdCounter"), "character counter") < max(character_ids):
        raise ValueError("Snapshot character counter precedes owned characters")
    if _integer(user.get("ItemIdCounter"), "inventory counter") < max(item_ids, default=0):
        raise ValueError("Snapshot inventory counter precedes owned items")
    party = user.get("Party")
    if not isinstance(party, dict) or not isinstance(party.get("Characters"), list):
        raise ValueError("Invalid snapshot party")
    for character in party["Characters"]:
        if character is not None and (type(character) is not int or character not in character_ids):
            raise ValueError("Snapshot party references an unowned character")
    for hero in user["Characters"]:
        for key in (
            "Weapon1",
            "Weapon2",
            "Accessory1",
            "Costume",
            "Orb1",
            "Orb2",
            "Merch",
            "Relic",
        ):
            reference = hero.get(key)
            if reference is not None and (type(reference) is not int or reference not in item_ids):
                raise ValueError("Snapshot equipment references an unowned item")
    return user_id


def _validate_startup_reads(reads, user_id):
    if not isinstance(reads, dict) or not STARTUP_READS <= reads.keys() <= STARTUP_READS | {
        "/heavenhold/enter",
        "/inbox/list",
        "/lobby-village/enter-shop",
        "/shop/enter-heavenholdshop",
        "/shop/enter-heavenholdfarmshop",
    }:
        raise ValueError("Snapshot requires the four startup reads and recognized optional reads")
    for response in reads.values():
        if (
            not isinstance(response, dict)
            or set(response) != {"body_type", "value"}
            or type(response["body_type"]) is not int
            or response["body_type"] != 1
            or not isinstance(response["value"], dict)
        ):
            raise ValueError("Invalid preserved startup response")
    if "/inbox/list" in reads and not isinstance(
        reads["/inbox/list"]["value"].get("InboxItems"), list
    ):
        raise ValueError("The optional inbox read must contain its InboxItems list")
    if "/heavenhold/enter" in reads:
        entry = reads["/heavenhold/enter"]["value"]
        if not isinstance(entry.get("UserHeavenHold"), dict) or entry.get("User") not in (None, {}):
            raise ValueError("Legacy Heavenhold entry requires its UserHeavenHold resource")
        if entry["UserHeavenHold"].get("UserId", user_id) != user_id:
            raise ValueError("Legacy Heavenhold belongs to another account")
    from guardian_tales.settlement.heavenhold_shops import OFFER_KEYS, RESOURCES, validate_stock

    for route in reads.keys() & OFFER_KEYS.keys():
        shop = reads[route]["value"]
        if shop.get("User") not in (None, {}):
            raise ValueError("Shop entry contains an unapplied account delta")
        state = shop.get(RESOURCES[route], {})
        if not isinstance(state, dict) or state.get("UserId", user_id) != user_id:
            raise ValueError("Invalid shop account resource")
        validate_stock(route, shop.get(OFFER_KEYS[route]))
    if "/lobby-village/enter-shop" in reads:
        shop = reads["/lobby-village/enter-shop"]["value"]
        offers = shop.get("LobbyVillageShopItems")
        if not isinstance(offers, list) or not all(isinstance(row, dict) for row in offers):
            raise ValueError("The optional village shop read must contain its offer list")
        if shop.get("User") not in (None, {}):
            raise ValueError("Village shop read contains an unapplied account delta")
    collection = reads["/collection/list-all"]["value"]
    if any(
        not isinstance(collection.get(key), list)
        for key in ("NewItems", "NewCustomCollections", "NewItemMastery")
    ):
        raise ValueError("Snapshot collection is missing its new-entry lists")
    if reads["/lobby-village/enter"]["value"].get("User") not in (None, {}):
        raise ValueError("Village read contains an unapplied account delta")


def _validate_stage_progresses(progresses):
    if not isinstance(progresses, dict):
        raise ValueError("Invalid preserved stage progress map")
    for stage, encoded in progresses.items():
        if (
            not stage.isdecimal()
            or int(stage) <= 0
            or (encoded is not None and not isinstance(encoded, str))
        ):
            raise ValueError("Invalid preserved stage progress entry")
        if encoded is None:
            continue
        try:
            base64.b64decode(encoded, validate=True)
        except (ValueError, UnicodeError) as error:
            raise ValueError("Invalid preserved stage progress encoding") from error
