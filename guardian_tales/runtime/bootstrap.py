# SPDX-License-Identifier: Apache-2.0
"""Observed bootstrap responses backed by a single local guest identity.

This is a loopback development service. Official credentials are never validated,
stored or sent elsewhere. A successful sign-in does not imply playable game state.
"""

import json
from datetime import datetime, timezone

from guardian_tales.accounts.account import ACCOUNT_ROUTES, valid_name, valid_prologue_info
from guardian_tales.accounts.snapshots import (
    ACCOUNT_READS,
    IMPORTED_MUTATIONS,
    is_imported,
    preserved_read,
    validate_preserved_request,
)
from guardian_tales.campaigns import story_interactions, story_rewards, story_world_pass
from guardian_tales.campaigns.campaign_complete import campaign_test_enabled
from guardian_tales.content.reference import compressed_empty_list
from guardian_tales.content.versions import is_kr
from guardian_tales.modes import classic_coop, colosseum
from guardian_tales.modes.guild.guild_war_static import (
    bootstrap_override as guild_war_bootstrap_override,
)
from guardian_tales.modes.guild.punchking_static import (
    bootstrap_override as punchking_bootstrap_override,
)
from guardian_tales.modes.guild.raid_static import bootstrap_override as raid_bootstrap_override
from guardian_tales.rewards import (
    attendance,
    daily_compass,
    daily_progress,
    festival_missions,
    live_event_rewards,
    offline_ad_actions,
    offline_ads,
)

from . import account_actions, mode_dispatch, static_response
from .account_actions import HERO_MUTATION_HANDLERS as HERO_MUTATION_HANDLERS
from .api_json import json_response, read_json_body
from .bootstrap_routes import BOOTSTRAP_ROUTES, PRE_SIGN_IN_ROUTES, STATIC_SEEDS
from .bootstrap_routes import LOCAL_MODE_HANDLERS as LOCAL_MODE_HANDLERS
from .bootstrap_routes import LOCAL_MODE_READS as LOCAL_MODE_READS
from .bootstrap_routes import PUSH_MODE_HANDLERS as PUSH_MODE_HANDLERS
from .guest import GuestStore as GuestStore
from .guest import utc_now as utc_now
from .protocol import Packet, PacketError


def static_seed(references, filename, body):
    seed = guild_war_bootstrap_override(references, filename, body)
    if seed is None:
        seed = punchking_bootstrap_override(references, filename, body)
    if seed is None:
        seed = raid_bootstrap_override(references, filename, body)
    return references.read_bytes(filename) if seed is None else seed


class BootstrapSession:
    def __init__(self, store):
        self.store = store
        self.signed_in = False
        self.request_epoch = None
        self.colosseum_opponents = ()
        self.classic_coop = classic_coop.Practice()
        self.pending_pushes = []

    def take_pushes(self):
        queued = tuple(self.pending_pushes)
        self.pending_pushes.clear()
        return queued

    def handle(self, request):
        try:
            return self.game_response(request)
        except ValueError as error:
            raise PacketError(str(error)) from error

    def game_response(self, request):
        route = request["api"]
        data = (
            daily_compass.rules(self.store.account)
            if self.signed_in and route in daily_progress.WATCH
            else None
        )
        if data:
            daily_progress.begin_day(self.store.account, datetime.now(timezone.utc))
        response = self._handle(request)
        ad_pass = (
            self.signed_in
            and response.body_type == 1
            and not response.result_type
            and b'"AccountBuffs":' in response.body
            and offline_ads.rules(self.store.account)
        )
        ad_counters = (
            self.signed_in
            and response.body_type == 1
            and not response.result_type
            and b'"UserClaimedReward":' in response.body
        )
        calendars = (
            self.signed_in
            and response.body_type == 1
            and not response.result_type
            and b'"AttendanceEvents":' in response.body
        )
        if not (data or ad_pass or ad_counters or calendars):
            return response
        payload = json.loads(response.body)
        if data:
            check_in = route == attendance.GUILD_ROUTE and (
                attendance.guild_attended_today(self.store.account, payload.get("GuildMember"))
                or "UserMission" in payload
            )
            payload["UserMission"] = daily_progress.read(
                self.store.account, attendance=check_in, data=data
            )
        if ad_pass:
            payload = offline_ads.account_view(payload)
        if ad_counters:
            offline_ad_actions.account_view(payload, self.store.account)
        if calendars:
            live_event_rewards.filter_attendance_response(
                self.store.account, payload, datetime.now(timezone.utc)
            )
        return json_response(request, payload)

    def _operation_id(self, request):
        epoch = self.request_epoch or self.store.request_epoch(True)
        return epoch + ":" + str(request["sequence_id"])

    def _handle(self, request):
        if (
            request["version"] != 1
            or request["packet_type"] != 0
            or request["result_type"] != 0
            or request["reliable_type"] != 0
            or not request["sequence_id"]
            or request["hint"]
        ):
            raise PacketError("Unsupported API request header")
        route = request["api"]
        if route not in BOOTSTRAP_ROUTES:
            raise PacketError("API operation not implemented")
        body = read_json_body(request)
        if not self.signed_in and route not in PRE_SIGN_IN_ROUTES:
            raise PacketError("Local guest sign-in required")
        if route == "/auth/get-previews":
            return json_response(request, self.store.account_preview(body))

        # Local handlers own their routes even when a snapshot has a saved response.
        response = self._local_response(request, body)
        if response is not None:
            return response
        if self.signed_in and is_imported(self.store.db):
            response = self._imported_response(request, body)
            if response is not None:
                return response
        response = self._mode_response(request, body)
        if response is not None:
            return response
        if route in ACCOUNT_ROUTES:
            return self._account_response(request, body)
        if route in STATIC_SEEDS or route == "/static-data/device-specific-settings":
            return self._static_response(request, body)
        return self._server_response(request, body)

    def _local_response(self, request, body):
        return mode_dispatch.local_response(self, request, body)

    def _imported_response(self, request, body):
        route = request["api"]
        test_story = (
            route.startswith("/stage/")
            or route in story_interactions.ROUTES
            or route in story_rewards.ROUTES
            or route in story_world_pass.ROUTES
        ) and campaign_test_enabled(self.store.db)
        if (
            route in ACCOUNT_ROUTES
            and route not in ACCOUNT_READS | IMPORTED_MUTATIONS
            and not test_story
        ):
            raise PacketError("Imported-account operation requires its own validated contract")
        if story_rewards.is_story_feature(route, body) and not campaign_test_enabled(self.store.db):
            raise PacketError(
                "Imported account requires campaign test mode for story feature rewards"
            )
        # The Secret Shop overlays its saved offers with the current village's counters.
        preserved = (
            None
            if test_story
            or route == "/lobby-village/enter-shop"
            or (route == offline_ads.INIT and offline_ads.rules(self.store.account))
            else preserved_read(self.store.db, route)
        )
        if preserved is not None:
            try:
                validate_preserved_request(route, body)
            except ValueError as error:
                raise PacketError(str(error)) from error
            return json_response(request, preserved)
        return None

    def _mode_response(self, request, body):
        return mode_dispatch.mode_response(self, request, body)

    def _action_response(self, handler, request, body):
        try:
            value = handler(
                self.store.account, request["api"], body, lambda: self._operation_id(request)
            )
            if value is not account_actions.UNHANDLED:
                return json_response(request, value)
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
        return None

    def _account_response(self, request, body):
        route = request["api"]
        if route == "/auth/sign-up/v2":
            if (
                not isinstance(body, dict)
                or type(body.get("AuthKind")) is not int
                or not 0 <= body["AuthKind"] <= 0x7FFFFFFF
                or not isinstance(body.get("AccessToken"), str)
                or len(body["AccessToken"]) > 131072
                or not valid_name(body.get("Name"))
                or not valid_prologue_info(body.get("Info"))
            ):
                raise PacketError("Malformed local prologue sign-up")
            try:
                self.store.account.complete_prologue(body["Name"], body["Info"])
            except ValueError as exc:
                raise PacketError(str(exc)) from exc
            # Fresh signup precedes API sign-in. ServerTimeHandler and
            # MyUserKeyHandler consume the same keys as the sign-in response.
            self.signed_in = True
            self.request_epoch = self.store.request_epoch(False)
            return json_response(request, self.store.sign_in())
        response = self._action_response(account_actions.dispatch, request, body)
        if response is not None:
            return response

        # Story and festival mission validators report errors to handle() directly.
        if route in story_world_pass.ROUTES:
            return json_response(request, story_world_pass.handle(self.store.account, route, body))
        if route in story_interactions.ROUTES:
            operation_id = self._operation_id(request)
            return json_response(
                request, story_interactions.handle(self.store.account, route, body, operation_id)
            )
        if route in story_rewards.ROUTES or story_rewards.is_story_feature(route, body):
            return json_response(request, story_rewards.claim(self.store.account, route, body))
        response = self._action_response(account_actions.progression, request, body)
        if response is not None:
            return response
        if route == festival_missions.ROUTE:
            return json_response(request, festival_missions.claim(self.store.account, body))
        if route == "/festival-pass/claim-all":
            try:
                return json_response(request, self.store.account.claim_festival_pass(body))
            except ValueError as exc:
                raise PacketError(str(exc)) from exc
        if route == "/auth/check-name":
            name = body.get("Name") if isinstance(body, dict) else None
            if not valid_name(name):
                return Packet(
                    packet_type=1,
                    body_type=1,
                    sequence_id=request["sequence_id"],
                    result_type=1,
                    error="ERROR_USER_NAME_INVALID_LENGTH",
                    body=b"{}",
                )
            # The native prologue success callback ignores the response body.
            # This is validation only; it does not change the saved profile.
            return json_response(request, {})
        if route == "/auth/sign-name":
            if (
                not isinstance(body, dict)
                or not valid_name(body.get("Name"))
                or not valid_prologue_info(body.get("Info"))
            ):
                raise PacketError("Malformed local prologue selection")
            try:
                value = self.store.account.complete_prologue(body["Name"], body["Info"])
            except ValueError as exc:
                raise PacketError(str(exc)) from exc
            return json_response(request, value)
        try:
            if route in colosseum.BATTLE_ROUTES:
                value = colosseum.read(
                    self.store.account,
                    route,
                    body,
                    last_served_opponents=self.colosseum_opponents,
                )
            else:
                value = self.store.account.read(route, body)
        except ValueError as exc:
            raise PacketError(str(exc)) from exc
        if route in colosseum.OPPONENT_LIST_ROUTES:
            self.colosseum_opponents = value["Opponents"]
        return json_response(request, value)

    def _static_response(self, request, body):
        return static_response.respond(self.store, request, body, static_seed)

    def _server_response(self, request, body):
        route = request["api"]
        if route == "/auth/get-server-info":
            korea = is_kr(self.store.references.client["version"])
            value = {
                "ServerTime": self.store.server_time(),
                "StartOfDay": "00:00:00",
                "InMaintenance": False,
                "ServerInfo": {
                    "PatchServer": None,
                    "PurchaseBlockApplyAppStore": False,
                    "PurchaseBlockApplyGooglePlay": False,
                    "PurchaseBlockTimeFrom": "2022-10-05T22:00:00+09:00",
                    "PurchaseBlockTimeTo": "2022-10-05T23:59:00+09:00",
                },
                "Mode": 0,
                "Build": 2 if korea else 1,
                "Region": 1 if korea else 6,
                "World": 1,
            }
        elif route == "/announcement/all":
            return Packet(
                packet_type=1,
                body_type=2,
                sequence_id=request["sequence_id"],
                body=compressed_empty_list(),
            )
        elif route in ("/auth/sign-up", "/auth/sign-in"):
            is_signup = route == "/auth/sign-up"
            if (
                not isinstance(body, dict)
                or type(body.get("AuthKind")) is not int
                or not 0 <= body["AuthKind"] <= 0x7FFFFFFF
                or not isinstance(body.get("AccessToken"), str)
                or len(body["AccessToken"]) > 131072
                or not is_signup
                and type(body.get("Reconnect")) is not bool
            ):
                raise PacketError("Malformed local authentication request")
            # AccessToken is deliberately not retained. All connections in this
            # local development instance use the same isolated guest identity.
            value = self.store.sign_in()
            self.request_epoch = self.store.request_epoch(False if is_signup else body["Reconnect"])
            self.colosseum_opponents = ()
            self.signed_in = True
        else:
            raise PacketError("API operation not implemented")
        return json_response(request, value)
