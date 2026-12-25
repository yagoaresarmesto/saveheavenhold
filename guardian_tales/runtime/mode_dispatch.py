# SPDX-License-Identifier: Apache-2.0
"""Game mode requests before and after imported account checks."""

from guardian_tales.heroes import knight_training, training_unlock
from guardian_tales.lobby_ui.lobby import LOBBY_ROUTES
from guardian_tales.lobby_ui.lobby import respond as lobby_response
from guardian_tales.lobby_ui.play_menu import PLAY_MENU_ROUTES
from guardian_tales.lobby_ui.play_menu import read as play_menu_read
from guardian_tales.modes import classic_coop, mini_games, single_raid
from guardian_tales.modes.expedition import coop_room, expedition
from guardian_tales.modes.guild import scarecrow
from guardian_tales.modes.guild.punchking import ACTIONS as PUNCHKING_ACTIONS
from guardian_tales.modes.guild.punchking import ROUTES as PUNCHKING_ROUTES
from guardian_tales.modes.guild.punchking import handle as handle_punchking
from guardian_tales.modes.kamazone import kamazone_practice, kamazone_preview, kamazone_run
from guardian_tales.modes.orbital.orbital import (
    ORBITAL_ENTRY_ROUTE,
    ORBITAL_EXIT_ROUTE,
    ORBITAL_FORMATION_ROUTE,
)
from guardian_tales.modes.orbital.orbital import end as end_orbital
from guardian_tales.modes.orbital.orbital import enter as enter_orbital
from guardian_tales.modes.orbital.orbital import save_formation as save_orbital_formation
from guardian_tales.modes.tetis import tetis
from guardian_tales.rewards import offline_ad_actions
from guardian_tales.settlement import village_buildings
from guardian_tales.teams import multi_presets, preset_reads

from .api_json import json_response
from .bootstrap_routes import LOCAL_MODE_HANDLERS, LOCAL_MODE_READS, PUSH_MODE_HANDLERS
from .protocol import Packet, PacketError


def local_response(session, request, body):
    route = request["api"]
    if route in PUSH_MODE_HANDLERS:
        try:
            result, pushes = PUSH_MODE_HANDLERS[route](
                session.store.account, route, body, session._operation_id(request)
            )
            response = json_response(request, result)
        except coop_room.RoomNotFound:
            return Packet(
                packet_type=1,
                body_type=1,
                body=b"{}",
                result_type=1,
                error="ERROR_PLAYROOM_NOT_FOUND",
                sequence_id=request["sequence_id"],
            )
        except (ValueError, FileNotFoundError) as exc:
            raise PacketError(str(exc)) from exc
        session.pending_pushes.extend(pushes)
        return response
    if route in village_buildings.ROUTES:
        operation_id = session._operation_id(request)
        result = village_buildings.handle(session.store.account, route, body, operation_id)
        return json_response(request, result)
    if route in knight_training.ROUTES or route == training_unlock.ROUTE:
        operation_id = session._operation_id(request)
        if route == training_unlock.ROUTE:
            result = training_unlock.unlock(session.store.account, body, operation_id)
        else:
            result = knight_training.handle(session.store.account, route, body, operation_id)
        return json_response(request, result)
    if route in preset_reads.ROUTES:
        return json_response(request, preset_reads.read(session.store.account, route, body))
    if route in mini_games.ROUTES:
        try:
            operation = None
            if route == mini_games.SAVE:
                operation = session._operation_id(request)
            return mini_games.respond(session.store.account, request, body, operation)
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in LOCAL_MODE_HANDLERS:
        try:
            operation_id = None
            if route not in LOCAL_MODE_READS:
                operation_id = session._operation_id(request)
            handler = LOCAL_MODE_HANDLERS[route]
            return json_response(request, handler(session.store.account, route, body, operation_id))
        except offline_ad_actions.AdUnavailable:
            return Packet(
                packet_type=1,
                body_type=1,
                body=b"{}",
                result_type=1,
                error="ERROR_ROUTER_INVALID_PARAM",
                sequence_id=request["sequence_id"],
            )
        except (ValueError, FileNotFoundError) as exc:
            raise PacketError(str(exc)) from exc
    if route in single_raid.ROUTES:
        try:
            operation_id = None
            if route in single_raid.MUTATIONS:
                operation_id = session._operation_id(request)
            return json_response(
                request, single_raid.handle(session.store.account, route, body, operation_id)
            )
        except (OSError, ValueError) as exc:
            raise PacketError(str(exc)) from exc
    if route in scarecrow.ROUTES:
        epoch = session.request_epoch or session.store.request_epoch(True)
        return json_response(
            request,
            scarecrow.handle(session.store.account, route, body, epoch, request["sequence_id"]),
        )
    if route in tetis.ROUTES:
        try:
            return json_response(
                request,
                tetis.handle(session.store.account, route, body, session._operation_id(request)),
            )
        except (ValueError, FileNotFoundError) as exc:
            raise PacketError(str(exc)) from exc
    if route in ("/auth/unpause", "/auth/get-server-time"):
        if body not in (None, {}):
            raise PacketError("Clock synchronization accepts no parameters")
        return json_response(
            request, {"ServerTime": session.store.server_time(), "StartOfDay": "00:00:00"}
        )
    if (
        route == classic_coop.LEAVE
        and isinstance(body, dict)
        and type(body.get("StageId")) is int
        and body["StageId"] == classic_coop.STAGE_ID
    ):
        try:
            return json_response(request, classic_coop.leave(session.store.account))
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in PUNCHKING_ROUTES:
        try:
            operation_id = None
            if route in PUNCHKING_ACTIONS:
                operation_id = session._operation_id(request)
            return json_response(
                request,
                handle_punchking(session.store.account, route, body, operation_id),
            )
        except ValueError as error:
            raise PacketError(str(error)) from error
    return None


def mode_response(session, request, body):
    route = request["api"]
    if route in kamazone_run.ROUTES:
        try:
            selected, source = kamazone_preview.selected_source(session.store.account)
            extras = kamazone_run.handle(
                session.store.account,
                source,
                selected["season_id"],
                route,
                body,
                session._operation_id(request),
            )
            response = kamazone_preview.enter(session.store.account, {"IsPartial": False})
            response.update(extras)
            return json_response(request, response)
        except (OSError, ValueError) as exc:
            raise PacketError(str(exc)) from exc
    if route == kamazone_practice.SAVE:
        try:
            selected, source = kamazone_preview.selected_source(session.store.account)
            kamazone_practice.save(
                session.store.references,
                source,
                selected["season_id"],
                body,
                session._operation_id(request),
            )
            # Return a complete idle singleton, including an exact positive-
            # level Benefits array, so cleared selections do not linger and
            # partial model defaults cannot erase the preview's other fields.
            return json_response(
                request, kamazone_preview.enter(session.store.account, {"IsPartial": False})
            )
        except (OSError, ValueError) as exc:
            raise PacketError(str(exc)) from exc
    if route in kamazone_preview.ROUTES:
        try:
            operation = (
                kamazone_preview.enter
                if route == kamazone_preview.ROUTE
                else kamazone_preview.rankings
            )
            return json_response(request, operation(session.store.account, body))
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route == ORBITAL_ENTRY_ROUTE:
        try:
            return json_response(request, enter_orbital(session.store, body))
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in (ORBITAL_EXIT_ROUTE, ORBITAL_FORMATION_ROUTE):
        try:
            operation_id = session._operation_id(request)
            operation = end_orbital if route == ORBITAL_EXIT_ROUTE else save_orbital_formation
            return json_response(request, operation(session.store, body, operation_id))
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in multi_presets.ROUTES:
        try:
            operation_id = session._operation_id(request)
            return json_response(
                request, multi_presets.handle(session.store.account, route, body, operation_id)
            )
        except ValueError as error:
            raise PacketError(str(error)) from error
    if route in PLAY_MENU_ROUTES:
        try:
            return json_response(request, play_menu_read(session.store, route, body))
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in expedition.ROUTES:
        try:
            operation_id = None
            if route in expedition.progression.FIELDS:
                operation_id = session._operation_id(request)
            return json_response(request, expedition.read(session.store, route, body, operation_id))
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in classic_coop.ROUTES:
        try:
            operation_id = None
            if route == classic_coop.SELECT:
                operation_id = session._operation_id(request)
            return json_response(
                request,
                session.classic_coop.respond(session.store.account, route, body, operation_id),
            )
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    if route in LOBBY_ROUTES:
        try:
            return lobby_response(request, session.store.references, session.store.db, body)
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
    return None
