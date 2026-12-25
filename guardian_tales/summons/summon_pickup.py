# SPDX-License-Identifier: Apache-2.0
"""Time-limited Global collaboration pickup banners and their draw pools."""

import json
import secrets
from datetime import timedelta
from functools import lru_cache

from guardian_tales.accounts.snapshots import is_imported
from guardian_tales.content.static_tables import source_tables
from guardian_tales.content.versions import build_for
from guardian_tales.core.limits import INT_MAX, MAX_REVISION
from guardian_tales.core.validation import integer
from guardian_tales.modes.guild.punchking_season import timestamp

COLLABORATION = 7
HERO = 704
WEAPON = 9050604
MEDIA = {
    "Character": "media/summon/v3.58_20261112_hero_l2n2.$codec.mp4",
    "Weapon": "media/summon/v3.58_20261112_item_l2n2.$codec.mp4",
}


@lru_cache(maxsize=2)
def _catalog(path, stamp, size):
    tables = source_tables(path.read_bytes())
    if not {"heroes", "items", "liveevent", "seasondate", "constants"} <= tables.keys():
        return None
    heroes = json.loads(tables["heroes"][1])
    items = json.loads(tables["items"][1])
    events = json.loads(tables["liveevent"][1]).get("CollaborationEvents", [])
    event = next((r for r in events if r["Id"] == COLLABORATION), None)
    if not event:
        return None
    periods = json.loads(tables["seasondate"][1]).get("EventPeriod", [])
    period = next((r for r in periods if r["Id"] == event["SeasonId"]), None)
    if (
        not period
        or not any(
            r["Id"] == HERO
            and r.get("OriginId") == HERO
            and r.get("CollaborationId") == COLLABORATION
            for r in heroes
        )
        or not any(
            r["Id"] == WEAPON
            and r.get("ExclusiveCharacterId") == HERO
            and r.get("CollaborationId") == COLLABORATION
            and r.get("Summonable") is True
            for r in items
        )
    ):
        return None
    season_id = period["Id"]
    key = str(season_id)
    season = {name: period[name] for name in ("Id", "From", "To")}
    season["CollaborationId"] = COLLABORATION

    def banner(kind, **fields):
        return {
            key: [
                dict(
                    fields,
                    SeasonId=season_id,
                    IsNew=True,
                    BannerFilename=None,
                    MediaFilename=MEDIA[kind],
                )
            ]
        }

    wire = {
        "PickUpSeason": {key: season},
        "PickUpCharacter": banner(
            "Character",
            CharacterOriginId=HERO,
            SummonCategory=3,
            SummonEventType=0,
            ChangeWeight=0.5,
        ),
        "PickUpWeapon": banner(
            "Weapon", ItemId=WEAPON, SummonCategory=2, SummonEventType=1, ChangeWeight=2 / 3
        ),
    }
    hero_pools = {"Normal": [], "Story": [], "Unique": [], "Featured": [HERO]}
    constants = json.loads(tables["constants"][1])
    non_summon = set(constants.get("NonSummonCharacterIds", []))
    for row in heroes:
        group = row.get("SummonCategory")
        if (
            row.get("Playable")
            and row["Id"] == row.get("OriginId")
            and group in hero_pools
            and not row.get("CollaborationId")
            and row["Id"] not in non_summon
        ):
            hero_pools[group].append(row["Id"])
    weapon_pools = {1: [], 2: [], 3: [], 4: [], "Exclusive": [], "Featured": [(WEAPON, 4)]}
    for row in items:
        if (
            row.get("Type") != "weapon"
            or not row.get("Summonable")
            or row.get("Limited")
            or row.get("CollaborationId")
        ):
            continue
        rarity = row.get("Rarity")
        origin = row.get("OriginRarity")
        if rarity not in (1, 2, 3, 4) or (rarity >= 2 and origin not in (2, 3, 4)):
            continue
        if row.get("ExclusiveCharacterId"):
            if rarity == origin:
                weapon_pools["Exclusive"].append((row["Id"], rarity))
        else:
            weapon_pools[rarity].append((row["Id"], rarity))
    return (
        timestamp(period, "From"),
        timestamp(period, "To") + timedelta(seconds=1),
        wire,
        hero_pools,
        weapon_pools,
        frozenset(constants.get("SummonExceptionRuleWithCharacterOriginId", [])),
    )


def supports_pickup(references):
    return build_for(references.client["version"]).pickup_collaboration == COLLABORATION


def _for_version(references):
    if references is None or not supports_pickup(references):
        return None
    path = references.directory / "static_data_get.bin"
    if not path.is_file():
        return None
    stat = path.stat()
    return _catalog(path, stat.st_mtime_ns, stat.st_size)


def active_pickup(references, now):
    catalog = _for_version(references)
    return catalog[2] if catalog and catalog[0] <= now < catalog[1] else {}


def draw_pools(references, request, kind, now, owned=()):
    if not request.get("IsPickUp"):
        return None
    catalog = _for_version(references)
    if (
        not catalog
        or not catalog[0] <= now < catalog[1]
        or str(request["PickUpKey"]) not in catalog[2]["PickUpSeason"]
    ):
        raise ValueError("This pickup banner is unavailable")
    pools = catalog[3 if kind == "Character" else 4]
    if kind == "Character":
        # The Knight cannot be drawn. White Beast and the player's World 5 hero
        # join the pool once their origin has been obtained in the story.
        excluded = {1, 2} | (catalog[5] - set(owned))
        pools = dict(pools, Story=[spec for spec in pools["Story"] if spec not in excluded])
    if not all(pools.values()):
        raise ValueError("The pickup draw pool is incomplete")
    return pools


def pick(pools, kind, tenth):
    # Published Global pickup rates, scaled to eight thousand integer outcomes.
    if kind == "Character":
        weights = (
            ("Featured", 110),
            ("Unique", 110),
            ("Story", 7780 if tenth else 1520),
            ("Normal", 0 if tenth else 6260),
        )
    else:
        weights = (
            ("Featured", 160),
            ("Exclusive", 80),
            (4, 240),
            (3, 7520 if tenth else 720),
            (2, 0 if tenth else 2160),
            (1, 0 if tenth else 4640),
        )
    roll = secrets.randbelow(8000)
    for category, weight in weights:
        if roll < weight:
            return secrets.choice(pools[category])
        roll -= weight
    raise AssertionError("Invalid pickup weights")


def credit_tickets(shop, count):
    tickets = shop.get("CollaborationPickUpTickets")
    if not isinstance(tickets, dict):
        raise ValueError("Invalid saved collaboration pickup tickets")
    current = tickets.get(str(COLLABORATION), 0)
    if not integer(current, INT_MAX - count) or not integer(shop.get("Cas"), MAX_REVISION - 1):
        raise ValueError("Invalid saved collaboration pickup ticket balance or revision")
    tickets[str(COLLABORATION)] = current + count
    shop["Cas"] += 1


def check_pickup_exchange(account, request):
    if request not in (None, {}):
        raise ValueError("Pickup ticket exchange check accepts no parameters")
    shop = account.profile()["UserShop"]
    counters = [shop["SummonPickUpTickets"], shop["CollaborationPickUpTickets"]]
    for values in counters:
        if not isinstance(values, dict):
            raise ValueError("Invalid saved pickup coupon map")
        for key, amount in values.items():
            if (
                not isinstance(key, str)
                or not key.isascii()
                or not key.isdecimal()
                or key.startswith("0")
                or len(key) > 10
                or int(key) > 0x7FFFFFFF
                or type(amount) is not int
                or not 0 <= amount <= 0x7FFFFFFFFFFFFFFF
            ):
                raise ValueError("Invalid saved pickup coupon counter")
    if (counters[0] or set(counters[1]) - {str(COLLABORATION)}) and not is_imported(account.db):
        raise ValueError("Exchange of existing local event pickup tickets is not implemented")
    # Returning the current shop preserves every imported counter and revision.
    # Empty result maps mean no conversion occurred; no coupons are cleared and
    # no replacement items, currency or synthetic receipts are created.
    return {
        "UserShop": shop,
        "ExchangeSummonPickUpTickets": {},
        "ExchangeCollaborationPickUpTickets": {},
    }
