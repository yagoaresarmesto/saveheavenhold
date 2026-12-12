# SPDX-License-Identifier: Apache-2.0
"""Look up selected keys in the optional decoded English client table."""

import hashlib
from collections import OrderedDict
from threading import Lock

from guardian_tales.content.native_rows import read_binary_rows
from guardian_tales.modes.guild.raid_custom import binary_name_hash

_lookups = OrderedDict()
_lock = Lock()


def _lookup(data, hashes):
    key = (hashlib.sha256(data).digest(), hashes)
    with _lock:
        if key in _lookups:
            _lookups.move_to_end(key)
            return _lookups[key]
        entries = read_binary_rows(data, require_id=False, max_count=500000)
        labels = {h: raw.decode("utf-8") for _, h, raw in entries if h in hashes}
        # Retain just the requested translations, never the entire unpacked client table.
        _lookups[key] = labels
        if len(_lookups) > 8:
            _lookups.popitem(last=False)
        return labels


def english_labels(references, catalog_hash, keys, *, installed_fallback=False):
    path = references.directory / f"andras-trial-strings-{catalog_hash}.bin"
    if not path.is_file():
        path = references.directory / "strings-bin-enUS"
    try:
        wanted = {binary_name_hash(key): key for key in keys}
        if not wanted:
            return {}
        if path.is_file():
            data = path.read_bytes()
        elif installed_fallback:
            # Some packs include the client resource without a decoded reference table.
            from guardian_tales.content.dump_codec import decrypt

            source = references.directory.parent / "resources/files/static_data/strings-bin-enUS"
            _, data = decrypt(source.read_bytes())
        else:
            return {}
        labels = _lookup(data, frozenset(wanted))
        return {wanted[key]: label for key, label in labels.items()}
    except (OSError, ValueError):
        return {}
