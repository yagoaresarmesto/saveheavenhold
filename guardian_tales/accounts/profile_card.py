# SPDX-License-Identifier: Apache-2.0
"""Read the player's profile and the offline guild master's display card."""

from guardian_tales.heroes.characters import new_character
from guardian_tales.modes.guild.guild_menu import (
    GUILD_MASTER,
    SCARECROW_INDIVIDUAL,
    SCARECROW_RECORDS,
    own_guild,
)
from guardian_tales.modes.guild.guild_menu import read as guild_read

from .profile_stickers import owned_packs
from .profile_stickers import saved as saved_stickers

SUMMARY = "/user/get-user-summary"


def _number(value, label, nullable=False):
    if nullable and value is None:
        return None
    if type(value) is not int or not -0x80000000 <= value <= 0x7FFFFFFF:
        raise ValueError("Invalid saved profile-card " + label)
    return value


def _master_profile(account, user_id):
    view = own_guild(account, None)
    for member in view["GuildMembers"]:
        if member["UserId"] != user_id or member.get("Type") != GUILD_MASTER:
            continue
        # The roster assigns the placeholder ID, including any collision fallback.
        # Build a separate guest in memory so no player resources are shared.
        avatar = member["Avatar"]
        user = account.references.json("new_guest_profile.json")["User"]
        user.update(
            Id=user_id,
            Name=member["Name"],
            HashTag=member["HashTag"],
            FrameId=avatar["FrameId"],
            Characters=[new_character(1, avatar["CharacterId"])],
            CharacterIdCounter=1,
            RepresentativeCharacterId=1,
            Party={"Id": 0, "Characters": [1]},
        )
        return {
            "User": user,
            "GuildMember": member,
            "UserRecord": {},
            "UserProgress": {},
        }, view["Guild"]
    raise ValueError("The requested profile is unavailable in this local account")


def _profile_target(account, request):
    """Return a profile and, only for the display master, its roster's guild."""
    if (
        not isinstance(request, dict)
        or set(request) != {"UserId"}
        or type(request["UserId"]) is not int
        or not 1 <= request["UserId"] <= 0x7FFFFFFF
    ):
        raise ValueError("Profile cards require one positive integer UserId")
    profile = account.profile()
    user, record, progress = (profile[k] for k in ("User", "UserRecord", "UserProgress"))
    if not isinstance(user, dict) or type(user.get("Id")) is not int:
        raise ValueError("Invalid saved profile-card user")
    if request["UserId"] != user["Id"]:
        return _master_profile(account, request["UserId"])
    if not isinstance(record, dict) or not isinstance(progress, dict):
        raise ValueError("Invalid saved profile-card records")
    return profile, None


def summary(account, route, request, operation_id=None):
    profile, master_guild = _profile_target(account, request)
    record = profile["UserRecord"]
    guild = master_guild or own_guild(account, None)["Guild"] or {}
    scarecrows = []
    if master_guild:
        scarecrows = [0] * len(SCARECROW_RECORDS)
    elif guild:
        scores = guild_read(account, SCARECROW_INDIVIDUAL, None)["MyScore"]
        scarecrows = [score or 0 for score in scores]
    return {
        "UserSummary": {
            "User": profile["User"],
            "Trophy": _number(record.get("ArenaTrophy", 0), "ArenaTrophy", nullable=True),
            "Rank": _number(record.get("ArenaRank"), "ArenaRank", nullable=True),
            "GuildName": guild.get("Name"),
            "GuildEmblem": guild.get("Emblem"),
            "Scarecrow": scarecrows,
        }
    }


def read(account, request):
    profile, master_guild = _profile_target(account, request)
    user, record, progress = (profile[k] for k in ("User", "UserRecord", "UserProgress"))
    misc = record.get("Misc", {})
    tower = progress.get("TowerInfinity", {})
    if not isinstance(misc, dict) or not isinstance(tower, dict):
        raise ValueError("Invalid saved profile-card records")
    board, stickers = (None, []) if master_guild else saved_stickers(account.db)
    card = {
        "User": user,
        # The own-profile native callback replaces these with the current
        # representative avatar and device-local badge before rendering.
        "Avatar": profile["GuildMember"]["Avatar"] if master_guild else None,
        "Badge": None,
        "TowerInfinityFloor": _number(tower.get("Floor"), "floor", nullable=True),
        "SelectedBoard": board,
        "AttachedStickers": stickers,
        "GuildName": master_guild["Name"] if master_guild else None,
        "GuildRaidDamage": 0,
        "Scarecrow": [0] * len(SCARECROW_RECORDS) if master_guild else [],
        "UnlockFriend": False,
        "PunchKingScore": None,
        "CoopExpeditionLike": None,
        "RogueChessHighScore": None,
    }
    for key in ("ArenaTrophy", "ArenaRank", "ColosseumTrophy", "ColosseumRank"):
        nullable = key.endswith("Rank")
        card[key] = _number(record.get(key, None if nullable else 0), key, nullable)
    for key in (
        "ChampionArenaHighestRank",
        "ChampionArenaHighestTrophy",
        "DeathMatchHighestRank",
        "DeathMatchHighestTrophy",
    ):
        card[key] = _number(misc.get(key), key, nullable=True)
    return {"UserProfileCard": card, "UserStickerPacks": owned_packs(profile)}
