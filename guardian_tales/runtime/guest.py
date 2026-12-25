# SPDX-License-Identifier: Apache-2.0
"""Local guest identity, request epochs, regional clock and sign-in state."""

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import datetime, timezone

from guardian_tales.accounts.account import AccountStore
from guardian_tales.content.regions import KST
from guardian_tales.content.versions import app_id, is_kr
from guardian_tales.rewards import daily_progress, return_event


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class GuestStore:
    def __init__(self, db, reference_dir=None):
        self.db = db
        self.account = AccountStore(db, reference_dir)
        self.references = self.account.references
        db.execute(
            "CREATE TABLE IF NOT EXISTS guest (id INTEGER PRIMARY KEY CHECK(id=1), uuid TEXT NOT NULL, created_at TEXT NOT NULL, last_sign_in TEXT, sign_in_count INTEGER NOT NULL DEFAULT 0)"
        )
        db.execute(
            "INSERT OR IGNORE INTO guest(id,uuid,created_at) VALUES(1,?,?)",
            (str(uuid.uuid4()), utc_now()),
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS client_request_state (id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT NOT NULL)"
        )
        db.execute("INSERT OR IGNORE INTO client_request_state VALUES(1,?)", (str(uuid.uuid4()),))
        db.commit()

    def server_time(self, stamp=None):
        """Report the selected service's clock while keeping persisted timestamps in UTC."""
        stamp = stamp or utc_now()
        if is_kr(self.references.client["version"]):
            return datetime.fromisoformat(stamp).astimezone(KST).isoformat(timespec="microseconds")
        return stamp

    def request_epoch(self, reconnect):
        with self.db:
            if not reconnect:
                self.db.execute(
                    "UPDATE client_request_state SET epoch=? WHERE id=1", (str(uuid.uuid4()),)
                )
        return self.db.execute("SELECT epoch FROM client_request_state WHERE id=1").fetchone()[0]

    def platform_credentials(self):
        """Generate this server's own guest token; never copy official tokens."""
        with self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS guest_secrets (name TEXT PRIMARY KEY,value BLOB NOT NULL)"
            )
            for name in ("signing_key", "guest_token"):
                self.db.execute(
                    "INSERT OR IGNORE INTO guest_secrets VALUES(?,?)",
                    (name, secrets.token_bytes(32)),
                )
        keys = dict(self.db.execute("SELECT name,value FROM guest_secrets"))
        guest_uuid = self.db.execute("SELECT uuid FROM guest WHERE id=1").fetchone()[0]

        def b64(data):
            return base64.b64encode(data).decode().rstrip("=")

        header = b64(b'{"alg":"HS256","typ":"JWT"}')
        # DecodeKATPayload in this client reads standard Base64 segment 1.
        # Claims/casing follow KPUser.DecodeToken. This is a local issuer only.
        payload = b64(
            json.dumps(
                {
                    "PlayerId": guest_uuid,
                    "AuthCode": "LOCAL",
                    "Exp": int(time.time()) + 3600,
                    "BindingInfo": {},
                    "Issuer": "guardian-local",
                },
                separators=(",", ":"),
            ).encode()
        )
        signed = header + "." + payload
        signature = b64(hmac.new(keys["signing_key"], signed.encode(), hashlib.sha256).digest())
        return {
            "kongAccessToken": signed + "." + signature,
            "guestToken": "local." + keys["guest_token"].hex(),
        }

    def account_preview(self, body):
        if (
            not isinstance(body, dict)
            or set(body) != {"AppId", "AuthKind", "AccessToken"}
            or body["AppId"] != app_id(self.references.client["version"])
            or type(body["AuthKind"]) is not int
            or body["AuthKind"] not in (0, 2)
            or not isinstance(body["AccessToken"], str)
            or not body["AccessToken"].isascii()
            or not 1 <= len(body["AccessToken"]) <= 4096
        ):
            raise ValueError("Invalid local account preview request")
        if not self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='guest_secrets'"
        ).fetchone():
            raise ValueError("A local platform token is required for account previews")
        keys = dict(self.db.execute("SELECT name,value FROM guest_secrets"))
        if not {"signing_key", "guest_token"} <= keys.keys():
            raise ValueError("A local platform token is required for account previews")
        guest_uuid = self.db.execute("SELECT uuid FROM guest WHERE id=1").fetchone()[0]
        token = body["AccessToken"]
        if not hmac.compare_digest(token, "local." + keys["guest_token"].hex()):
            try:
                header, payload, signature = token.split(".")
                signed = f"{header}.{payload}".encode("ascii")
                mac = hmac.new(keys["signing_key"], signed, hashlib.sha256).digest()
                if not hmac.compare_digest(signature, base64.b64encode(mac).decode().rstrip("=")):
                    raise ValueError("Invalid token signature")
                claims = json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4)))
                if (
                    not isinstance(claims, dict)
                    or claims.get("Issuer") != "guardian-local"
                    or claims.get("PlayerId") != guest_uuid
                    or type(claims.get("Exp")) is not int
                    or claims["Exp"] <= time.time()
                ):
                    raise ValueError("Invalid or expired local account claims")
            except ValueError as exc:
                raise ValueError("A current local platform token is required for previews") from exc
        if self.account.needs_prologue():
            return {"Previews": []}
        user = self.account.profile()["User"]
        leader = user.get("RepresentativeCharacterId") or next(
            (i for i in user.get("Party", {}).get("Characters", ()) if i), 0
        )
        character = next((r["CharacterId"] for r in user["Characters"] if r["Id"] == leader), None)
        return {
            "Previews": [
                {
                    "UserId": user["Id"],
                    "HashTag": user.get("HashTag", ""),
                    "World": 1,
                    "PlatformId": guest_uuid,
                    "PlatformKind": body["AuthKind"],
                    "Name": user["Name"],
                    "RepresentativeCharacterSpecId": character,
                }
            ]
        }

    def sign_in(self):
        now = utc_now()
        with self.db:
            identity = self.db.execute(
                "SELECT id,uuid,created_at,last_sign_in FROM guest WHERE id=1"
            ).fetchone()
            profile = self.account.profile()
            return_event.on_login(self.account, profile, identity[3], datetime.fromisoformat(now))
            self.db.execute(
                "UPDATE guest SET last_sign_in=?,sign_in_count=sign_in_count+1 WHERE id=1", (now,)
            )
        _, guest_uuid, created_at, last = identity
        daily_progress.begin_day(self.account, datetime.fromisoformat(now))
        user_id = profile["User"]["Id"]
        return {
            "GuildMember": None,
            "ServerTime": self.server_time(now),
            "StartOfDay": "00:00:00",
            "TimeWarpSpan": None,
            "UserId": user_id,
            "Uuid": guest_uuid,
            "NeedPrologue": self.account.needs_prologue(),
            "CreatedAt": created_at,
            "Playtime": 0,
            "LastSignIn": last or now,
        }
