# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
# Copyright (c) 2026 JetHome. All rights reserved.
"""Device identity records — device-scoped identity, versions 1 and 2.

A self-contained 256-byte signed blob stored as the JEEFS file
``device.id``. The record carries its own magic ("JHDEVID\\0") and
record_version. Version 2 holds an ECDSA P-384 signature and defines the
bytes it covers; the library builds that message and does no cryptography.
"""

from __future__ import annotations

import binascii
import struct
from dataclasses import dataclass
from typing import TypeVar

from .constants_generated import (
    EEPROM_DEVID_MAGIC,
    EEPROM_DEVID_SIGNING_SIZE,
    EEPROM_EMPTYBYTE,
    EEPROM_ERASEDBYTE,
    EEPROM_FIELDS,
    EEPROM_FIELDS_DEVICEIDENTITYV1,
    EEPROM_FIELDS_DEVICEIDENTITYV2,
    EEPROM_HEADER_SIZE,
    SIGNATURE_SIZES,
    SIGNATURES_DEVICEIDENTITYV1,
    SIGNATURES_DEVICEIDENTITYV2,
    SignatureAlgorithm,
)
from .header import EEPROMHeaderV3, _pack_bounded, _unpack_string, detect_version

RECORD_SIZE = 256
RECORD_VERSION = 1
_CRC_COVERAGE = 252

_RecordT = TypeVar("_RecordT", bound="_DeviceIdentity")


@dataclass
class _DeviceIdentity:
    """Fields and codec shared by the record versions.

    Model, serial and hardware revision of the device.

    All three string fields are bounded (printable ASCII, every byte of
    the field usable, NUL optional at full length). Fields derivable
    from the factory database by device_serial are deliberately absent.
    """

    device_model: str = ""
    device_serial: str = ""
    hw_revision: str = ""
    signature: bytes = b""
    signature_algorithm: SignatureAlgorithm = SignatureAlgorithm.NONE
    timestamp: int = 0

    # Set by each record version
    RECORD_VERSION = 0
    FIELDS = EEPROM_FIELDS_DEVICEIDENTITYV1
    SIGNATURES = frozenset[SignatureAlgorithm]()

    def __post_init__(self) -> None:
        if not isinstance(self.signature_algorithm, SignatureAlgorithm):
            self.signature_algorithm = SignatureAlgorithm.from_int(self.signature_algorithm)

    @staticmethod
    def crc32_of(data: bytes) -> int:
        """CRC32 over the covered bytes (0-251), IEEE 802.3."""
        return binascii.crc32(data[:_CRC_COVERAGE]) & 0xFFFFFFFF

    def validate(self) -> list[str]:
        """Return a list of error messages; empty means valid."""
        errors: list[str] = []
        for name in ("device_model", "device_serial", "hw_revision"):
            value = getattr(self, name)
            limit = self.FIELDS[name][1]
            if value and len(value.encode("utf-8")) > limit:
                errors.append(f"{name} too long: {len(value.encode('utf-8'))} bytes (max {limit})")
        try:
            algorithm = self._allowed_algorithm()
        except ValueError as e:
            errors.append(str(e))
            return errors
        expected = SIGNATURE_SIZES[algorithm]
        if algorithm != SignatureAlgorithm.NONE:
            if len(self.signature) != expected:
                errors.append(
                    f"signature size mismatch: {algorithm.name} "
                    f"expects {expected} bytes, got {len(self.signature)}"
                )
        elif self.signature:
            errors.append("signature provided but signature_algorithm is NONE")
        return errors

    def _allowed_algorithm(self) -> SignatureAlgorithm:
        """The algorithm, or ValueError when this record version may not carry it.

        The attribute may have been assigned a plain int after construction.
        """
        algorithm = SignatureAlgorithm.from_int(self.signature_algorithm)
        if algorithm not in self.SIGNATURES:
            raise ValueError(f"{algorithm.name} is not allowed in record v{self.RECORD_VERSION}")
        return algorithm

    def _check_signature(self) -> None:
        """Refuse a signature this record version cannot hold.

        Writing one would run over the timestamp and the CRC and still seal
        a valid-looking record.
        """
        self._allowed_algorithm()
        field_size = self.FIELDS["signature"][1]
        if len(self.signature) > field_size:
            raise ValueError(f"signature is {len(self.signature)} bytes, the field holds {field_size}")

    def _encode(self) -> bytearray:
        """The record without its timestamp and CRC."""
        rec = bytearray(RECORD_SIZE)
        rec[0:8] = EEPROM_DEVID_MAGIC
        rec[8] = self.RECORD_VERSION
        rec[9] = int(self.signature_algorithm)

        for name in ("device_model", "device_serial", "hw_revision"):
            off, sz = self.FIELDS[name]
            rec[off : off + sz] = _pack_bounded(getattr(self, name), sz)

        if self.signature:
            off = self.FIELDS["signature"][0]
            rec[off : off + len(self.signature)] = self.signature
        return rec

    def to_bytes(self) -> bytes:
        """Serialize into the 256-byte record (reserved space zeroed).

        Raises ValueError for an algorithm this record version may not carry
        and for a signature that does not fit.
        """
        self._check_signature()
        rec = self._encode()
        struct.pack_into("<q", rec, self.FIELDS["timestamp"][0], self.timestamp)

        crc = self.crc32_of(bytes(rec))
        struct.pack_into("<I", rec, self.FIELDS["crc32"][0], crc)
        return bytes(rec)

    @classmethod
    def _extra_fields(cls, data: bytes) -> dict[str, int]:
        """Constructor arguments for the fields only this version has."""
        return {}

    @classmethod
    def from_bytes(cls: type[_RecordT], data: bytes) -> _RecordT:
        """Parse a 256-byte record; strict version gates per the spec."""
        if len(data) < RECORD_SIZE:
            raise ValueError(f"Data too short: {len(data)} bytes (need {RECORD_SIZE})")
        if data[0:8] != EEPROM_DEVID_MAGIC:
            raise ValueError(f"Invalid record magic: {data[0:8]!r}")
        if data[8] != cls.RECORD_VERSION:
            raise ValueError(f"Unknown record_version: {data[8]}")
        try:
            sig_algo = SignatureAlgorithm.from_int(data[9])
        except ValueError as e:
            raise ValueError(f"Unknown signature_version: {data[9]}") from e
        if sig_algo not in cls.SIGNATURES:
            raise ValueError(f"signature_version {data[9]} is not allowed in record v{cls.RECORD_VERSION}")

        def get_str(name: str) -> str:
            off, sz = cls.FIELDS[name]
            return _unpack_string(data[off : off + sz])

        sig_size = SIGNATURE_SIZES.get(sig_algo, 0)
        sig_off = cls.FIELDS["signature"][0]
        signature = bytes(data[sig_off : sig_off + sig_size]) if sig_size else b""
        timestamp = struct.unpack_from("<q", data, cls.FIELDS["timestamp"][0])[0]

        return cls(
            device_model=get_str("device_model"),
            device_serial=get_str("device_serial"),
            hw_revision=get_str("hw_revision"),
            signature=signature,
            signature_algorithm=sig_algo,
            timestamp=timestamp,
            **cls._extra_fields(data),
        )

    def verify_crc(self, data: bytes) -> bool:
        """Check the stored CRC32 of a raw record buffer."""
        if len(data) < RECORD_SIZE:
            return False
        stored = struct.unpack_from("<I", data, self.FIELDS["crc32"][0])[0]
        return stored == self.crc32_of(data)


@dataclass
class DeviceIdentityV1(_DeviceIdentity):
    """Device identity record v1: ECDSA P-192/P-256 signature or none."""

    RECORD_VERSION = RECORD_VERSION
    FIELDS = EEPROM_FIELDS_DEVICEIDENTITYV1
    SIGNATURES = SIGNATURES_DEVICEIDENTITYV1


@dataclass
class DeviceIdentityV2(_DeviceIdentity):
    """Device identity record v2: ECDSA P-384 signature or none.

    ``key_id`` names the signing key, 0 = not stated; the library gives the
    numbers no meaning. ``signing_bytes`` builds the message to sign.
    """

    key_id: int = 0

    RECORD_VERSION = 2
    FIELDS = EEPROM_FIELDS_DEVICEIDENTITYV2
    SIGNATURES = SIGNATURES_DEVICEIDENTITYV2

    def validate(self) -> list[str]:
        """Return a list of error messages; empty means valid."""
        errors = super().validate()
        if not 0 <= self.key_id <= 0xFF:
            errors.append(f"key_id {self.key_id} outside 0..255")
        return errors

    def _check_signature(self) -> None:
        super()._check_signature()
        algorithm = self._allowed_algorithm()
        expected = SIGNATURE_SIZES[algorithm]
        if len(self.signature) != expected:
            raise ValueError(f"{algorithm.name} expects a signature of {expected} bytes, got {len(self.signature)}")

    def _encode(self) -> bytearray:
        if not 0 <= self.key_id <= 0xFF:
            raise ValueError(f"key_id {self.key_id} outside 0..255")
        rec = super()._encode()
        rec[self.FIELDS["key_id"][0]] = self.key_id
        return rec

    @classmethod
    def _extra_fields(cls, data: bytes) -> dict[str, int]:
        return {"key_id": data[cls.FIELDS["key_id"][0]]}

    def signing_bytes(self, header: bytes | EEPROMHeaderV3) -> bytes:
        """Build the message to sign for this record.

        Set every field and ``signature_algorithm=SECP384R1`` first; the
        signature itself may still be empty. ``header`` is the board header
        of the same EEPROM, as an object or as stored bytes.

        To verify a record that was read, pass its stored bytes to
        ``devid_signing_bytes`` instead: this object does not keep reserved
        bytes, which are part of the message.
        """
        raw = header if isinstance(header, (bytes, bytearray, memoryview)) else header.to_bytes()
        for name in ("device_model", "device_serial", "hw_revision"):
            limit = self.FIELDS[name][1]
            if len(getattr(self, name).encode("utf-8")) > limit:
                raise ValueError(f"{name} is longer than {limit} bytes: the signature would cover a cut value")
        unsigned = bytearray(self._encode())
        off, size = self.FIELDS["signature"]
        unsigned[off : off + size] = bytes(size)
        return devid_signing_bytes(bytes(raw), bytes(unsigned))


def devid_signing_bytes(header: bytes, record: bytes) -> bytes:
    """Build the 218-byte message a DeviceIdentityV2 signature covers.

    Bytes 0-147 of the record followed by the usid, cpuid and mac fields of
    the board header v3/v4 from the same EEPROM, all as stored. Signer and
    verifier hash it with SHA-384.

    Raises ValueError without a complete header v3/v4 or a DeviceIdentityV2
    whose signature_version is SECP384R1, and when the header has no cpuid:
    the signature would be bound to no chip. The CRCs are not checked;
    verify both before trusting what was read.
    """
    if detect_version(header) not in (3, 4) or len(header) < EEPROM_HEADER_SIZE:
        raise ValueError("no complete board header v3 or v4")
    if DeviceIdentityV2.from_bytes(record).signature_algorithm != SignatureAlgorithm.SECP384R1:
        raise ValueError("the record does not state the signature algorithm SECP384R1")
    # v3 and v4 have these fields at the same offsets, one after another
    if header[EEPROM_FIELDS["cpuid"][0]] in (EEPROM_EMPTYBYTE, EEPROM_ERASEDBYTE):
        raise ValueError("the board header has no cpuid: the signature would be bound to no chip")
    start = EEPROM_FIELDS["usid"][0]
    end = sum(EEPROM_FIELDS["mac"])
    message = bytes(record[: DeviceIdentityV2.FIELDS["signature"][0]]) + bytes(header[start:end])
    assert len(message) == EEPROM_DEVID_SIGNING_SIZE
    return message


def parse_device_identity(data: bytes) -> DeviceIdentityV1 | DeviceIdentityV2:
    """Parse a ``device.id`` record of either version.

    Raises ValueError for anything that is not a known record. The CRC is a
    separate check: ``record.verify_crc(data)``.
    """
    if len(data) >= RECORD_SIZE and data[0:8] == EEPROM_DEVID_MAGIC and data[8] == DeviceIdentityV2.RECORD_VERSION:
        return DeviceIdentityV2.from_bytes(data)
    return DeviceIdentityV1.from_bytes(data)
