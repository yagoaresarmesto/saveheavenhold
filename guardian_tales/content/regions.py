# SPDX-License-Identifier: Apache-2.0
"""Select a regional field without changing the other services in a shared table."""

import re
from datetime import datetime

from . import versions

GLOBAL = versions.GLOBAL.service
KOREA = versions.KOREA.service
KST = versions.KOREA.zone


def service_key(version):
    return versions.build_for(version).distribution.service


def service_for(references):
    return service_key(getattr(references, "client", {}).get("version"))


def regional_value(value, service=GLOBAL):
    if isinstance(value, dict):
        return value.get(service, value.get("Default", value.get("default")))
    return value


def service_timezone(service):
    # The existing Europe fixtures use UTC for timestamps without an offset.
    return KST if service == KOREA else versions.GLOBAL.zone


def timezone_for(references):
    return service_timezone(service_for(references))


def regional_date(text, service=GLOBAL):
    """Keep offsets even on KR rows with an unpadded month, day or hour."""
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2})(:.*)", text)
        if not match:
            raise
        year, month, day, hour, rest = match.groups()
        stamp = datetime.fromisoformat(f"{year}-{month:0>2}-{day:0>2}T{hour:0>2}{rest}")
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=service_timezone(service))
