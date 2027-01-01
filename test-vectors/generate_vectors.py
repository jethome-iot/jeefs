#!/usr/bin/env python3
# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
"""Generate reference .bin files from .json test vector descriptions.

Each .json in vectors/ describes a board header, a device.id record or the
message a device.id signature covers; this script produces the matching .bin
next to it. A signing vector also repeats the three byte strings as hex inside
its .json, and the script keeps them current.

Usage:
    python generate_vectors.py              # generate all
    python generate_vectors.py v3_header_nosig  # generate one
    python generate_vectors.py --check      # verify committed .bin match
"""

from __future__ import annotations

import binascii
import hashlib
import json
import struct
import sys
from pathlib import Path

VECTORS_DIR = Path(__file__).parent / "vectors"

# Field layout per version: list of (name, offset, size)
# Matches docs/format/header-v*.md exactly.
FIELDS_V3 = [
    ("magic", 0, 8),
    ("version", 8, 1),
    ("signature_version", 9, 1),
    ("fs_version", 10, 1),
    ("header_reserved", 11, 1),
    ("boardname", 12, 32),
    ("boardversion", 44, 32),
    ("serial", 76, 32),
    ("usid", 108, 32),
    ("cpuid", 140, 32),
    ("mac", 172, 6),
    ("reserved2", 178, 2),
    ("signature", 180, 64),
    ("timestamp", 244, 8),
    ("crc32", 252, 4),
]

FIELDS_V2 = [
    ("magic", 0, 8),
    ("version", 8, 1),
    ("reserved1", 9, 3),
    ("boardname", 12, 32),
    ("boardversion", 44, 32),
    ("serial", 76, 32),
    ("usid", 108, 32),
    ("cpuid", 140, 32),
    ("mac", 172, 6),
    ("reserved2", 178, 2),
    ("reserved3", 180, 72),
    ("crc32", 252, 4),
]

FIELDS_V1 = [
    ("magic", 0, 8),
    ("version", 8, 1),
    ("reserved1", 9, 3),
    ("boardname", 12, 32),
    ("boardversion", 44, 32),
    ("serial", 76, 32),
    ("usid", 108, 32),
    ("cpuid", 140, 32),
    ("mac", 172, 6),
    ("reserved2", 178, 2),
    ("modules", 180, 32),
    ("reserved3", 212, 296),
    ("crc32", 508, 4),
]

FIELDS_V4 = [
    (name if name != "serial" else "board_serial", off, size)
    for name, off, size in FIELDS_V3
]

VERSION_FIELDS = {1: FIELDS_V1, 2: FIELDS_V2, 3: FIELDS_V3, 4: FIELDS_V4}

# Device identity records (docs/format/device-identity-v*.md) — their own
# layouts, not header versions
FIELDS_DEVID_V1 = [
    ("magic", 0, 8),
    ("record_version", 8, 1),
    ("signature_version", 9, 1),
    ("reserved1", 10, 2),
    ("device_model", 12, 32),
    ("device_serial", 44, 32),
    ("hw_revision", 76, 16),
    ("flags", 92, 2),
    ("reserved2", 94, 86),
    ("signature", 180, 64),
    ("timestamp", 244, 8),
    ("crc32", 252, 4),
]

FIELDS_DEVID_V2 = [
    ("magic", 0, 8),
    ("record_version", 8, 1),
    ("signature_version", 9, 1),
    ("key_id", 10, 1),
    ("reserved1", 11, 1),
    ("device_model", 12, 32),
    ("device_serial", 44, 32),
    ("hw_revision", 76, 16),
    ("flags", 92, 2),
    ("reserved2", 94, 54),
    ("signature", 148, 96),
    ("timestamp", 244, 8),
    ("crc32", 252, 4),
]


def generate_record(spec: dict) -> bytes:
    """Build a device identity record from a .json description.

    A rejection vector (one with "expect") may name a version no layout
    exists for, and may state a wrong CRC in "stored_crc32".
    """
    data = spec["fields"]
    version = spec.get("record_version", 1)
    layout = {name: (off, size) for name, off, size in (FIELDS_DEVID_V2 if version == 2 else FIELDS_DEVID_V1)}
    buf = bytearray(256)
    buf[0:8] = b"JHDEVID\x00"
    buf[8] = version
    buf[9] = data.get("signature_version", 0)
    if "key_id" in data:
        buf[layout["key_id"][0]] = data["key_id"]
    for name in ("device_model", "device_serial", "hw_revision"):
        offset, size = layout[name]
        buf[offset : offset + size] = _pack_bounded(data.get(name, ""), size)
    sig = bytes.fromhex(data.get("signature_hex", ""))
    offset, size = layout["signature"]
    if len(sig) > size:
        raise ValueError(f"signature of {len(sig)} bytes does not fit the {size}-byte field")
    buf[offset : offset + len(sig)] = sig
    struct.pack_into("<q", buf, 244, data.get("timestamp", 0))
    crc = binascii.crc32(bytes(buf[:252])) & 0xFFFFFFFF
    if "stored_crc32" in spec:
        stored = int(spec["stored_crc32"], 16)
        if stored == crc:
            raise ValueError("stored_crc32 is the right CRC")
        crc = stored
    struct.pack_into("<I", buf, 252, crc)
    return bytes(buf)


def generate_signing(spec: dict) -> dict[str, bytes]:
    """Build a header, a v2 record and the message the signature covers.

    The message is put together from the field values and not cut out of the
    two structures, so that it checks their offsets as well.
    """
    header = spec["header"]["fields"]
    record = spec["record"]["fields"]
    # An empty MAC is six zero bytes in the header, and so in the message
    mac = _parse_mac(header["mac"]) or bytes(6)
    if len(mac) != 6:
        raise ValueError(f"mac of {len(mac)} bytes, the field holds 6")
    message = b"".join(
        (
            b"JHDEVID\x00",
            bytes([2, record["signature_version"], record["key_id"], 0]),
            _pack_bounded(record["device_model"], 32),
            _pack_bounded(record["device_serial"], 32),
            _pack_bounded(record["hw_revision"], 16),
            bytes(2 + 54),
            _pack_bounded(header["usid"], 32),
            _pack_bounded(header["cpuid"], 32),
            mac,
        )
    )
    return {
        "header": generate_binary(spec["header"]),
        "record": generate_record(spec["record"]),
        "signing_bytes": message,
        "sha384": hashlib.sha384(message).digest(),
    }


def _pack_string(value: str, size: int) -> bytes:
    encoded = value.encode("utf-8")[: size - 1]
    return encoded + b"\x00" * (size - len(encoded))


def _pack_bounded(value: str, size: int) -> bytes:
    """Bounded string (RFC #13): all bytes usable, NUL only when shorter."""
    encoded = value.encode("utf-8")[:size]
    return encoded + b"\x00" * (size - len(encoded))

# serial/usid/cpuid are bounded strings; boardname/boardversion stay
# NUL-terminated (RFC #13)
BOUNDED_FIELDS = {"serial", "board_serial", "usid", "cpuid"}


def _parse_mac(mac_str: str) -> bytes:
    return bytes.fromhex(mac_str.replace(":", "").replace("-", ""))


def generate_binary(spec: dict) -> bytes:
    version = spec["version"]
    header_size = spec["header_size"]
    crc_coverage = spec["crc_coverage"]
    fields_layout = VERSION_FIELDS[version]
    data = spec["fields"]

    buf = bytearray(header_size)

    # Magic + version (common to all)
    buf[0:8] = b"JETHOME\x00"
    buf[8] = version

    # Fill string fields (v4 names the serial slot board_serial)
    serial_key = "board_serial" if version == 4 else "serial"
    for field_name in ("boardname", "boardversion", serial_key, "usid", "cpuid"):
        value = data.get(field_name, "")
        pack = _pack_bounded if field_name in BOUNDED_FIELDS else _pack_string
        for name, offset, size in fields_layout:
            if name == field_name:
                buf[offset : offset + size] = pack(value, size)
                break

    # MAC
    mac_str = data.get("mac", "")
    if mac_str:
        for name, offset, size in fields_layout:
            if name == "mac":
                buf[offset : offset + size] = _parse_mac(mac_str)
                break

    # V3/V4 tail fields (identical layout)
    if version in (3, 4):
        buf[9] = data.get("signature_version", 0)

        sig_hex = data.get("signature_hex", "")
        if sig_hex:
            sig_bytes = bytes.fromhex(sig_hex)
            buf[180 : 180 + len(sig_bytes)] = sig_bytes

        timestamp = data.get("timestamp", 0)
        struct.pack_into("<q", buf, 244, timestamp)

    # CRC32 (last 4 bytes of header, covering bytes 0..crc_coverage-1)
    crc_value = binascii.crc32(bytes(buf[:crc_coverage])) & 0xFFFFFFFF
    crc_offset = header_size - 4
    struct.pack_into("<I", buf, crc_offset, crc_value)

    return bytes(buf)


def main() -> None:
    check_mode = "--check" in sys.argv[1:]
    args = [a for a in sys.argv[1:] if a != "--check"]
    filter_name = args[0] if args else None

    json_files = sorted(VECTORS_DIR.glob("*.json"))
    if not json_files:
        print(f"No .json files found in {VECTORS_DIR}")
        sys.exit(1)

    drifted = []
    matched = 0
    for json_path in json_files:
        stem = json_path.stem
        if filter_name and stem != filter_name:
            continue
        matched += 1

        with open(json_path) as f:
            spec = json.load(f)

        stale_hex = False
        if spec.get("struct") == "DeviceIdentitySigning":
            parts = generate_signing(spec)
            bin_data = parts["header"] + parts["record"] + parts["signing_bytes"]
            hex_data = {name: value.hex() for name, value in parts.items()}
            stale_hex = spec.get("hex") != hex_data
            spec["hex"] = hex_data
        elif spec.get("struct", "").startswith("DeviceIdentity"):
            bin_data = generate_record(spec)
        else:
            bin_data = generate_binary(spec)
        bin_path = json_path.with_suffix(".bin")
        if check_mode:
            committed = bin_path.read_bytes() if bin_path.exists() else None
            if stale_hex:
                drifted.append(json_path.name)
                print(f"  {stem}: DRIFT — the hex in {json_path.name} does not match its fields")
            elif committed != bin_data:
                drifted.append(bin_path.name)
                print(f"  {stem}: DRIFT — committed {bin_path.name} does not match its .json")
            else:
                print(f"  {stem}: OK")
        else:
            bin_path.write_bytes(bin_data)
            if stale_hex:
                json_path.write_text(json.dumps(spec, indent=4, ensure_ascii=False) + "\n")
            print(f"  {stem}: {len(bin_data)} bytes -> {bin_path.name}")

    if filter_name and matched == 0:
        print(f"No vector named {filter_name!r} in {VECTORS_DIR}")
        sys.exit(1)

    if check_mode and drifted:
        print(f"{len(drifted)} committed vector(s) drifted; regenerate with: python generate_vectors.py")
        sys.exit(1)


if __name__ == "__main__":
    main()
