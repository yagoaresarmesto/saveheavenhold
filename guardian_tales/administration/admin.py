# SPDX-License-Identifier: Apache-2.0
"""Manage fixed-stat test pins for the local account."""

import argparse
import json
import re
import sqlite3
from pathlib import Path

MAX_USER_REVISION = 0x7FFFFFFFFFFFFFFF


def validate_grant_parameters(amount, operation_id, reason, maximum):
    if type(amount) is not int or not 1 <= amount <= maximum:
        raise ValueError(f"Amount must be between 1 and {maximum}")
    if not isinstance(operation_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", operation_id
    ):
        raise ValueError(
            "Operation ID must contain 1..128 letters, digits, underscores, dots, colons or hyphens"
        )
    if (
        not isinstance(reason, str)
        or not 1 <= len(reason.strip()) <= 200
        or any(ord(c) < 32 or ord(c) == 127 for c in reason)
    ):
        raise ValueError(
            "Provide a nonempty reason up to 200 characters without control characters"
        )
    return reason.strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    pin = commands.add_parser(
        "grant-test-pin", help="Add a fixed-stat test pin to a stopped account"
    )
    pin.add_argument("--data-dir", type=Path, required=True)
    pin.add_argument("--reference-dir", type=Path, required=True)
    pin.add_argument("--operation-id", required=True)
    pin.add_argument("--reason", required=True)
    pin.add_argument("--defense", type=int, default=10000)
    pin.add_argument("--attack-percent", type=int, default=0)
    remove_pin = commands.add_parser(
        "remove-test-pin", help="Retire only a previously generated test pin"
    )
    remove_pin.add_argument("--data-dir", type=Path, required=True)
    remove_pin.add_argument("--operation-id", required=True)
    pin_history = commands.add_parser(
        "test-pin-history", help="Read private test-pin grant receipts"
    )
    pin_history.add_argument("--data-dir", type=Path, required=True)
    pin_history.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        from .admin_test_items import grant_test_pin, remove_test_pin, test_pin_history

        if args.action == "grant-test-pin":
            result = grant_test_pin(
                args.data_dir,
                args.reference_dir,
                args.operation_id,
                args.reason,
                args.defense,
                args.attack_percent,
            )
        elif args.action == "remove-test-pin":
            result = remove_test_pin(args.data_dir, args.operation_id)
        else:
            result = test_pin_history(args.data_dir, args.limit)
    except (ValueError, RuntimeError, OSError, sqlite3.Error, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
