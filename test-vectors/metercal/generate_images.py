#!/usr/bin/env python3
# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
"""Build the meter.cal EEPROM images described by cases.json.

Each case becomes images/<name>.bin: a board header followed by a JEEFS
file chain holding meter.cal (docs/format/meter-calibration-v1.md), with
the damage the case names. Needs the jeefs Python package.

Case keys (all optional except name and expected):
    blank             the whole image is 0xFF
    header_version    3 for a v3 board header (default: the manifest's)
    board_serial      the header's serial (default: the manifest's)
    fs_version        stamped into the header, CRC refreshed
    files_before      [[name, hex data], ...] before meter.cal
    file              meter.cal content from files/<file>
    file_hex_fill     [hex byte, count]: meter.cal content
    files_after       [[name, hex data], ...] after meter.cal
    set_link          [file name, address]: its nextFileAddress, header CRC
                      refreshed
    damage            [[where, byte offset], ...]: flip bit 0 of a byte;
                      where is "image", "<file>.header" or "<file>.data"
    set_byte          [[image offset, value], ...]: no CRC refreshed

Usage:
    python generate_images.py           # write images/*.bin
    python generate_images.py --check   # verify the committed images
"""

from __future__ import annotations

import binascii
import json
import struct
import sys
from pathlib import Path

from jeefs import EEPROMHeaderV3, EEPROMHeaderV4, build_image

HERE = Path(__file__).resolve().parent
FILES = HERE / "files"
IMAGES = HERE / "images"
FILE_NAME = "meter.cal"
HEADER_SIZE = 256
FILE_HEADER_SIZE = 28
FS_VERSION_OFFSET = 10


def _crc(data: bytes) -> int:
    return binascii.crc32(data) & 0xFFFFFFFF


def build_case(manifest: dict, case: dict) -> bytes:
    """The image bytes of one case."""
    size = manifest["image_size"]
    if case.get("blank"):
        return b"\xff" * size

    h = manifest["header"]
    serial = case.get("board_serial", h["board_serial"])
    if case.get("header_version", h["version"]) == 3:
        header = EEPROMHeaderV3(boardname=h["boardname"], boardversion=h["boardversion"], serial=serial)
    else:
        header = EEPROMHeaderV4(boardname=h["boardname"], boardversion=h["boardversion"], board_serial=serial)

    files = [(n, bytes.fromhex(d)) for n, d in case.get("files_before", [])]
    if "file" in case:
        files.append((FILE_NAME, (FILES / case["file"]).read_bytes()))
    elif "file_hex_fill" in case:
        byte, count = case["file_hex_fill"]
        files.append((FILE_NAME, bytes.fromhex(byte) * count))
    files += [(n, bytes.fromhex(d)) for n, d in case.get("files_after", [])]
    image = bytearray(build_image(header, files, size))

    # Locate the files in the chain build_image wrote: it may reorder them
    # (device.id always takes the first slot), so the list order is no guide.
    where = {"image": 0}
    offset = HEADER_SIZE
    while offset and files:
        name = bytes(image[offset : offset + 16]).split(b"\x00", 1)[0].decode("ascii")
        _, _, link = struct.unpack_from("<HIH", image, offset + 16)
        where[f"{name}.header"] = offset
        where[f"{name}.data"] = offset + FILE_HEADER_SIZE
        offset = link
    assert len(where) == 1 + 2 * len(files), "chain does not hold every file"

    if "fs_version" in case:
        image[FS_VERSION_OFFSET] = case["fs_version"]
        struct.pack_into("<I", image, HEADER_SIZE - 4, _crc(bytes(image[: HEADER_SIZE - 4])))
    if "set_link" in case:
        name, address = case["set_link"]
        at = where[f"{name}.header"]
        struct.pack_into("<H", image, at + 22, address)
        struct.pack_into("<I", image, at + 24, _crc(bytes(image[at : at + 24])))
    for place, byte in case.get("damage", []):
        image[where[place] + byte] ^= 0x01
    for at, value in case.get("set_byte", []):
        image[at] = value
    return bytes(image)


def load_manifest() -> dict:
    return json.loads((HERE / "cases.json").read_text())


def main() -> int:
    check = "--check" in sys.argv[1:]
    manifest = load_manifest()
    drifted = []
    IMAGES.mkdir(exist_ok=True)
    for case in manifest["cases"]:
        data = build_case(manifest, case)
        path = IMAGES / f"{case['name']}.bin"
        if check:
            if not path.exists() or path.read_bytes() != data:
                drifted.append(path.name)
        else:
            path.write_bytes(data)
    if drifted:
        print("drifted: " + ", ".join(drifted))
        return 1
    print(f"{len(manifest['cases'])} images {'match' if check else 'written'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
