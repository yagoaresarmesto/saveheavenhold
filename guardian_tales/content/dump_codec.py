# SPDX-License-Identifier: Apache-2.0
"""Bounded readers for the supported client's resource and APK metadata formats."""

import hashlib
import struct
import zlib

MAX_DECODED = 64 * 1024 * 1024


def cipher(key, iv):
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as error:
        raise ValueError('Dump imports require: pip install ".[dump-import]"') from error
    return Cipher(algorithms.AES(key), modes.CBC(iv))


def unpad(data):
    padding = data[-1] if data else 0
    if not 1 <= padding <= 16 or data[-padding:] != bytes([padding]) * padding:
        raise ValueError("Invalid encrypted resource padding")
    return data[:-padding]


def decode_resource(source, key, *, max_size):
    if len(key) != 32 or not 32 <= len(source) <= max_size or len(source) % 16:
        raise ValueError("Invalid encrypted resource envelope")
    decryptor = cipher(key, source[:16]).decryptor()
    padded = decryptor.update(source[16:]) + decryptor.finalize()
    compressed = unpad(padded)
    inflater = zlib.decompressobj(-15)
    try:
        raw = inflater.decompress(compressed, max_size + 1)
    except zlib.error as error:
        raise ValueError("Invalid encrypted resource compression") from error
    if len(raw) > max_size or not inflater.eof or inflater.unused_data:
        raise ValueError("Invalid encrypted resource length")
    return raw


def decrypt(data):
    if not 32 <= len(data) <= MAX_DECODED or len(data) % 16:
        raise ValueError("Invalid encrypted resource envelope")
    iv = data[:16]
    revision = struct.unpack("<i", bytes(iv[15 - i] ^ b"k0ng"[i] for i in range(4)))[0]
    if revision < 0:
        raise ValueError("Invalid resource revision")
    key = hashlib.sha256(("kongstudios" + str(revision)).encode()).digest()
    return revision, decode_resource(data, key, max_size=MAX_DECODED)


def apk_metadata(resource, library):
    """Recover the 3.57 metadata string pool using its own embedded XOR key.

    Neither native code nor managed code from the APK is executed. The footer
    masks the metadata offset with the first key word; sanity/version are zero.
    """
    if not 256 <= len(resource) <= MAX_DECODED or len(library) > 256 * 1024**2:
        raise ValueError("Unsupported APK metadata size")
    footer = struct.unpack_from("<I", resource, len(resource) - 4)[0]
    candidates = []
    for start in range(0, min(2**20, len(resource) - 256), 4):
        if struct.unpack_from("<I", resource, start)[0] ^ start != footer:
            continue
        at = library.find(resource[start : start + 8])
        if at < 0:
            continue
        for size in range(4, 129, 4):
            key = library[at : at + size]
            head = bytes(c ^ key[i % size] for i, c in enumerate(resource[start : start + 256]))
            pairs = [struct.unpack_from("<II", head, p) for p in range(8, 192, 8)]
            length = len(resource) - start - 4
            if pairs[0][0] >= 192 and all(o + n <= length for o, n in pairs):
                candidates.append((start, key))
    if len(candidates) != 1:
        raise ValueError("The APK metadata layout is unsupported")
    start, key = candidates[0]
    raw = bytes(c ^ key[i % len(key)] for i, c in enumerate(resource[start:-4]))
    offset, length = struct.unpack_from("<II", raw, 8)
    strings, string_size = struct.unpack_from("<II", raw, 16)
    if length % 8 or length // 8 > 200000:
        raise ValueError("Invalid APK literal index")
    result = []
    for pos in range(offset, offset + length, 8):
        size, index = struct.unpack_from("<II", raw, pos)
        if index + size > string_size:
            raise ValueError("Invalid APK literal bounds")
        result.append(raw[strings + index : strings + index + size].decode("utf-8"))

    # PrivateImplementationDetails arrays carry SHA-256 names. Recover the
    # 16-byte resource IV candidates without native addresses or fixed secrets.
    def section(pos):
        return struct.unpack_from("<II", raw, pos)

    names, names_size = section(24)

    def name(index):
        if not 0 <= index < names_size:
            raise ValueError("Invalid APK metadata name")
        end = raw.index(b"\0", names + index, names + names_size)
        return raw[names + index : end].decode("utf-8")

    types, type_size = section(0xA0)
    fields, field_size = section(0x60)
    defaults, default_size = section(0x40)
    values, value_size = section(0x48)
    if type_size % 88 or field_size % 12 or default_size % 12:
        raise ValueError("Unsupported APK metadata definitions")
    offsets = {
        index: offset
        for index, _, offset in (
            struct.unpack_from("<III", raw, pos)
            for pos in range(defaults, defaults + default_size, 12)
        )
    }
    ivs = set()
    for pos in range(types, types + type_size, 88):
        row = struct.unpack_from("<16i8H2I", raw, pos)
        if name(row[0]) != "<PrivateImplementationDetails>" or not row[18]:
            continue
        if row[8] < 0 or (row[8] + row[18]) * 12 > field_size:
            raise ValueError("Invalid APK metadata fields")
        for index in range(row[8], row[8] + row[18]):
            offset = offsets.get(index, value_size)
            if offset + 16 > value_size:
                continue
            data = raw[values + offset : values + offset + 16]
            label = name(struct.unpack_from("<I", raw, fields + index * 12)[0])
            if label == hashlib.sha256(data).hexdigest().upper():
                ivs.add(data)
    return result, sorted(ivs)


def tilemap(data, name, iv):
    if data.startswith(b"KONG"):
        return data
    if not 16 <= len(data) <= MAX_DECODED or len(data) % 16:
        raise ValueError("Invalid tilemap envelope")
    reader = cipher(hashlib.sha256(("kongstudios" + name).encode()).digest(), iv).decryptor()
    compressed = unpad(reader.update(data) + reader.finalize())
    inflater = zlib.decompressobj(-15)
    try:
        raw = inflater.decompress(compressed, MAX_DECODED + 1)
    except zlib.error as error:
        raise ValueError("Invalid tilemap compression") from error
    if (
        len(raw) > MAX_DECODED
        or not inflater.eof
        or inflater.unused_data
        or not raw.startswith(b"KONG")
    ):
        raise ValueError("Invalid tilemap content")
    return raw


def apk_manifest(data):
    """Read package/version/split from Android's binary XML, with strict bounds."""
    if not 8 <= len(data) <= 4 * 1024**2:
        raise ValueError("Invalid APK manifest size")
    kind, header, size = struct.unpack_from("<HHI", data)
    if kind != 3 or header != 8 or size != len(data):
        raise ValueError("Select an Android APK with a binary manifest")
    strings = None
    at = header
    while at < size:
        if at + 8 > size:
            break
        kind, head, length = struct.unpack_from("<HHI", data, at)
        end = at + length
        if head < 8 or length < head or end > size:
            raise ValueError("Invalid APK manifest chunk")
        if kind == 1:
            if head < 28:
                raise ValueError("Invalid APK string pool")
            count, _, flags, start, _ = struct.unpack_from("<5I", data, at + 8)
            if count > 100000 or head + 4 * count > length or start > length:
                raise ValueError("Invalid APK string index")
            utf8 = bool(flags & 0x100)
            strings = []

            def read_length(pos):
                width, mask = (1, 0x80) if utf8 else (2, 0x8000)
                if pos + width > end:
                    raise ValueError("Truncated APK string")
                value = int.from_bytes(data[pos : pos + width], "little")
                pos += width
                if value & mask:
                    if pos + width > end:
                        raise ValueError("Truncated APK string length")
                    value = ((value & (mask - 1)) << (width * 8)) | int.from_bytes(
                        data[pos : pos + width], "little"
                    )
                    pos += width
                return value, pos

            for index in range(count):
                pos = at + start + struct.unpack_from("<I", data, at + head + 4 * index)[0]
                chars, pos = read_length(pos)
                n, pos = read_length(pos) if utf8 else (chars * 2, pos)
                if pos + n + (1 if utf8 else 2) > end:
                    raise ValueError("Invalid APK string bounds")
                strings.append(data[pos : pos + n].decode("utf-8" if utf8 else "utf-16-le"))
        elif kind == 0x102 and strings is not None:
            if head != 16 or length < 36:
                raise ValueError("Invalid APK XML element")

            def string(index):
                if not 0 <= index < len(strings):
                    raise ValueError("Invalid APK string reference")
                return strings[index]

            name, attrs, stride, count = struct.unpack_from("<IHHH", data, at + 20)
            if string(name) == "manifest":
                begin = at + 16 + attrs
                if stride < 20 or begin < at + 36 or begin + count * stride > end:
                    raise ValueError("Invalid APK manifest attributes")
                result = {}
                for pos in range(begin, begin + count * stride, stride):
                    _, key, raw, value_size, _, value_type, value = struct.unpack_from(
                        "<IIIHBBI", data, pos
                    )
                    if value_size != 8:
                        raise ValueError("Invalid APK attribute value")
                    key = string(key)
                    if key in ("package", "versionName", "versionCode", "split", "isSplitRequired"):
                        if key in result:
                            raise ValueError("Duplicate APK manifest attribute")
                        result[key] = string(value) if value_type == 3 else value
                return result
        at = end
    raise ValueError("The APK manifest is incomplete")
