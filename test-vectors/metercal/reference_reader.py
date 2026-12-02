# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
"""Reference reader for meter.cal: the read procedure of
docs/format/meter-calibration-v1.md, step by step, over a whole EEPROM
image. It defines the expected outcomes of the vectors in cases.json;
it is test tooling, not a library API. Needs jsonschema.
"""

from __future__ import annotations

import binascii
import json
import struct
from pathlib import Path

from jsonschema import Draft202012Validator, validators

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "docs" / "format" / "meter-calibration-v1.schema.json"
MAGIC = b"JETHOME\x00"
HEADER_VERSIONS = (3, 4)
HEADER_SIZE = 256
FILE_HEADER_SIZE = 28
FILE_NAME = b"meter.cal"
MAX_SIZE = 2048
FORMAT_VERSION = 1
CHIPS = {"atm90e32as"}

NO_RECORD = "no_record"
CORRUPT = "corrupt"
UNSUPPORTED = "unsupported"
FOREIGN = "foreign"
OK = "ok"


def schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


# An integer is a JSON number written without a fraction or exponent: in
# Python's decoder that is an int, never a float such as 1.0 or 1e3.
_STRICT_TYPES = Draft202012Validator.TYPE_CHECKER.redefine(
    "integer", lambda _checker, value: isinstance(value, int) and not isinstance(value, bool)
)
StrictValidator = validators.extend(Draft202012Validator, type_checker=_STRICT_TYPES)


def _crc(data: bytes) -> int:
    return binascii.crc32(data) & 0xFFFFFFFF


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate key")
    return dict(pairs)


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def _is_integer(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def classify_file(data: bytes) -> tuple[str, dict | None]:
    """Steps 6-10: the outcome for the file's bytes alone, and the object."""
    if all(b == 0x00 for b in data) or all(b == 0xFF for b in data):
        return NO_RECORD, None
    if len(data) > MAX_SIZE or data.startswith(b"\xef\xbb\xbf"):
        return CORRUPT, None
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return CORRUPT, None
    if not isinstance(obj, dict):
        return CORRUPT, None
    version = obj.get("format_version")
    if not _is_integer(version):
        return CORRUPT, None
    if version != FORMAT_VERSION:
        return UNSUPPORTED, None
    chip = obj.get("chip")
    if not isinstance(chip, str):
        return CORRUPT, None
    if chip not in CHIPS:
        return UNSUPPORTED, None
    if not StrictValidator(schema()).is_valid(obj):
        return CORRUPT, None
    return OK, obj


def find_file(image: bytes, header_size: int) -> tuple[str, bytes | None]:
    """Step 5: walk the chain up to meter.cal, never past it."""
    offset = header_size
    while offset + FILE_HEADER_SIZE <= len(image):
        raw = image[offset : offset + FILE_HEADER_SIZE]
        if raw[0] in (0x00, 0xFF):
            return NO_RECORD, None  # unwritten slot: end of chain
        if _crc(raw[:24]) != struct.unpack_from("<I", raw, 24)[0] or raw[15] != 0:
            return CORRUPT, None
        data_size, data_crc, link = struct.unpack_from("<HIH", raw, 16)
        if data_size in (0, 0xFFFF):
            return CORRUPT, None
        end = offset + FILE_HEADER_SIZE + data_size
        if end > len(image):
            return CORRUPT, None
        link = 0 if link == 0xFFFF else link
        if link and (link != end or end + FILE_HEADER_SIZE > len(image)):
            return CORRUPT, None
        if raw[:16].split(b"\x00", 1)[0] == FILE_NAME:
            data = image[offset + FILE_HEADER_SIZE : end]
            return (OK, data) if _crc(data) == data_crc else (CORRUPT, None)
        if not link:
            return NO_RECORD, None
        offset = link
    return NO_RECORD, None


def classify_image(image: bytes, board_model: str | None = None) -> str:
    """Steps 1-12 over a whole EEPROM image."""
    if image[:8] != MAGIC:
        return NO_RECORD
    if len(image) <= 8:
        return CORRUPT  # the magic without a version byte: a cut header
    version = image[8]
    if version not in HEADER_VERSIONS:
        return UNSUPPORTED
    size = HEADER_SIZE
    if len(image) < size:
        return CORRUPT
    if _crc(image[: size - 4]) != struct.unpack_from("<I", image, size - 4)[0]:
        return CORRUPT
    fs_version = image[10]
    if fs_version not in (0, 1):
        return UNSUPPORTED
    if fs_version == 0:
        return NO_RECORD
    outcome, data = find_file(image, size)
    if outcome != OK:
        return outcome
    outcome, obj = classify_file(data)
    if outcome != OK:
        return outcome
    header_serial = image[76:108].split(b"\x00", 1)[0].decode("ascii", "replace")
    if version != 4 or header_serial != obj["board_serial"]:
        return FOREIGN
    if board_model is not None and obj["board_model"] != board_model:
        return FOREIGN
    return OK
