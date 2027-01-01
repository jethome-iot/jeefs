# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
"""Device identity record tests, versions 1 and 2."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from jeefs import (
    DeviceIdentityV1,
    DeviceIdentityV2,
    EEPROMHeaderV3,
    EEPROMHeaderV4,
    SignatureAlgorithm,
    devid_signing_bytes,
    parse_device_identity,
)
from jeefs.constants_generated import EEPROM_FIELDS_DEVICEIDENTITYV1 as F

VECTORS = Path(__file__).resolve().parents[2] / "test-vectors" / "vectors"
SIG96 = bytes(range(1, 97))


def vector(name):
    return (VECTORS / f"{name}.bin").read_bytes(), json.loads((VECTORS / f"{name}.json").read_text())


def mk(**kw):
    defaults = dict(device_model="JetHub-D2", device_serial="DSN-0001",
                    hw_revision="1.2a")
    defaults.update(kw)
    return DeviceIdentityV1(**defaults)


class TestRoundTrip:
    def test_to_bytes_layout(self):
        raw = mk().to_bytes()
        assert len(raw) == 256
        assert raw[0:8] == b"JHDEVID\x00"
        assert raw[8] == 1  # record_version
        off, sz = F["device_model"]
        assert raw[off : off + sz].split(b"\x00")[0] == b"JetHub-D2"

    def test_round_trip(self):
        rec = mk(device_serial="S" * 32, timestamp=1755200000)
        back = DeviceIdentityV1.from_bytes(rec.to_bytes())
        assert back.device_model == "JetHub-D2"
        assert back.device_serial == "S" * 32  # bounded: all 32 bytes usable
        assert back.hw_revision == "1.2a"
        assert back.timestamp == 1755200000
        assert back.verify_crc(rec.to_bytes())

    def test_flags_ignored_on_read(self):
        raw = bytearray(mk().to_bytes())
        raw[92] = 0x01  # reserved flags bit
        raw[94] = 0xAA  # reserved2
        rec = DeviceIdentityV1(device_model="x")
        crc = rec.crc32_of(bytes(raw))
        raw[252:256] = crc.to_bytes(4, "little")
        back = DeviceIdentityV1.from_bytes(bytes(raw))
        assert back.device_model == "JetHub-D2"


class TestStrictGates:
    def test_bad_magic(self):
        raw = bytearray(mk().to_bytes())
        raw[0] = ord("X")
        with pytest.raises(ValueError, match="magic"):
            DeviceIdentityV1.from_bytes(bytes(raw))

    def test_unknown_record_version(self):
        raw = bytearray(mk().to_bytes())
        raw[8] = 2
        with pytest.raises(ValueError, match="record_version"):
            DeviceIdentityV1.from_bytes(bytes(raw))

    def test_unknown_signature_version(self):
        raw = bytearray(mk().to_bytes())
        raw[9] = 7
        with pytest.raises(ValueError, match="signature"):
            DeviceIdentityV1.from_bytes(bytes(raw))

    def test_erased_buffers(self):
        for fill in (0x00, 0xFF):
            with pytest.raises(ValueError, match="magic"):
                DeviceIdentityV1.from_bytes(bytes([fill]) * 256)

    def test_validate_lengths(self):
        assert mk(device_serial="S" * 32).validate() == []
        assert any("device_serial" in e for e in mk(device_serial="S" * 33).validate())
        assert any("hw_revision" in e for e in mk(hw_revision="1" * 17).validate())


class TestCommittedVector:
    def test_parse_committed_record(self):
        raw, spec = vector("devid_record_v1")
        spec = spec["fields"]

        rec = DeviceIdentityV1.from_bytes(raw)
        assert rec.device_model == spec["device_model"]
        assert rec.device_serial == spec["device_serial"]
        assert rec.hw_revision == spec["hw_revision"]
        assert rec.timestamp == spec["timestamp"]
        assert rec.verify_crc(raw)


def mk2(**kw):
    return DeviceIdentityV2(**{"device_model": "JetHub-D2", "device_serial": "DSN-0001", "hw_revision": "1.2a", **kw})


class TestV2RoundTrip:
    def test_layout(self):
        raw = mk2(key_id=7, signature_algorithm=3, signature=SIG96, timestamp=1755200000).to_bytes()
        assert len(raw) == 256
        assert raw[8:12] == bytes([2, 3, 7, 0])
        assert raw[94:148] == bytes(54)
        assert raw[148:244] == SIG96
        assert int.from_bytes(raw[244:252], "little") == 1755200000

    def test_round_trip(self):
        rec = mk2(key_id=255, signature_algorithm=3, signature=SIG96, timestamp=-1)
        assert rec.validate() == []
        back = DeviceIdentityV2.from_bytes(rec.to_bytes())
        assert back == rec
        assert back.verify_crc(rec.to_bytes())

    def test_unsigned(self):
        rec = mk2()
        assert rec.validate() == []
        assert DeviceIdentityV2.from_bytes(rec.to_bytes()) == rec

    def test_v1_and_v2_are_separate_types(self):
        assert not isinstance(mk2(), DeviceIdentityV1)
        with pytest.raises(ValueError, match="record_version"):
            DeviceIdentityV1.from_bytes(mk2().to_bytes())
        with pytest.raises(ValueError, match="record_version"):
            DeviceIdentityV2.from_bytes(mk().to_bytes())


class TestV2Refusals:
    @pytest.mark.parametrize("algorithm, size", [(1, 48), (2, 64), (3, 95), (3, 97), (3, 0), (0, 96)])
    def test_wrong_signature(self, algorithm, size):
        rec = mk2(signature_algorithm=algorithm, signature=bytes(size))
        assert rec.validate()
        with pytest.raises(ValueError):
            rec.to_bytes()

    @pytest.mark.parametrize("key_id", [-1, 256])
    def test_key_id_range(self, key_id):
        assert any("key_id" in e for e in mk2(key_id=key_id).validate())
        with pytest.raises(ValueError, match="key_id"):
            mk2(key_id=key_id).to_bytes()

    @pytest.mark.parametrize("algorithm", [1, 2, 4, 255])
    def test_read_unallowed_algorithm(self, algorithm):
        raw = bytearray(mk2().to_bytes())
        raw[9] = algorithm
        with pytest.raises(ValueError, match="signature_version"):
            DeviceIdentityV2.from_bytes(bytes(raw))

    def test_p384_outside_v2(self):
        """A P-384 signature would run over the timestamp and the CRC."""
        for cls in (DeviceIdentityV1, EEPROMHeaderV3, EEPROMHeaderV4):
            obj = cls(signature_algorithm=3, signature=SIG96)
            assert any("SECP384R1" in e for e in obj.validate())
            with pytest.raises(ValueError):
                obj.to_bytes()

    @pytest.mark.parametrize("cls", [DeviceIdentityV1, DeviceIdentityV2, EEPROMHeaderV3, EEPROMHeaderV4])
    def test_plain_int_assigned_after_construction(self, cls):
        unallowed = 2 if cls is DeviceIdentityV2 else 3
        for algorithm, message in ((unallowed, "not allowed"), (99, "Unknown value=99")):
            obj = cls(signature=bytes(64))
            obj.signature_algorithm = algorithm
            assert any(message in e for e in obj.validate())
            with pytest.raises(ValueError, match=message):
                obj.to_bytes()


class TestSigningBytes:
    @pytest.mark.parametrize("version", [3, 4])
    def test_vector(self, version):
        raw, spec = vector(f"devid_signing_v{version}")
        header, record, message = raw[:256], raw[256:512], raw[512:]
        assert len(message) == 218
        assert devid_signing_bytes(header, record) == message
        assert spec["hex"]["signing_bytes"] == message.hex()

        # A signer has the values, not an EEPROM: no board name, no signature yet.
        h, r = spec["header"]["fields"], spec["record"]["fields"]
        board = (EEPROMHeaderV3 if version == 3 else EEPROMHeaderV4)(usid=h["usid"], cpuid=h["cpuid"], mac=h["mac"])
        rec = DeviceIdentityV2(
            device_model=r["device_model"],
            device_serial=r["device_serial"],
            hw_revision=r["hw_revision"],
            key_id=r["key_id"],
            signature_algorithm=SignatureAlgorithm.SECP384R1,
        )
        assert rec.signing_bytes(board) == message
        assert rec.signing_bytes(header) == message

        # The signature and the timestamp are not covered.
        done = replace(rec, signature=bytes.fromhex(r["signature_hex"]), timestamp=r["timestamp"])
        assert done.signing_bytes(header) == message
        assert done.to_bytes() == record

    def test_reserved_bytes_as_stored(self):
        raw, _ = vector("devid_signing_v4")
        record = bytearray(raw[256:512])
        record[11] = record[94] = 0xAA
        message = devid_signing_bytes(raw[:256], bytes(record))
        assert (message[11], message[94]) == (0xAA, 0xAA)

    def test_refusals(self):
        raw, _ = vector("devid_signing_v4")
        header, record = raw[:256], raw[256:512]

        def changed(data, at, value):
            return data[:at] + bytes([value]) + data[at + 1 :]

        for cpuid0 in (0x00, 0xFF):
            with pytest.raises(ValueError, match="cpuid"):
                devid_signing_bytes(changed(header, 140, cpuid0), record)
        for bad in (b"", header[:255], changed(header, 8, 2), changed(header, 0, 0)):
            with pytest.raises(ValueError, match="header"):
                devid_signing_bytes(bad, record)
        with pytest.raises(ValueError, match="SECP384R1"):
            devid_signing_bytes(header, changed(record, 9, 0))
        with pytest.raises(ValueError, match="record_version"):
            devid_signing_bytes(header, mk().to_bytes())
        with pytest.raises(ValueError):
            devid_signing_bytes(header, record[:255])
        with pytest.raises(ValueError, match="SECP384R1"):
            mk2().signing_bytes(header)
        with pytest.raises(ValueError, match="device_serial"):
            mk2(signature_algorithm=3, device_serial="S" * 33).signing_bytes(header)
        with pytest.raises(ValueError, match="cpuid"):
            mk2(signature_algorithm=3).signing_bytes(EEPROMHeaderV4(boardname="x"))

    def test_empty_usid_and_mac_pass(self):
        message = mk2(signature_algorithm=3).signing_bytes(EEPROMHeaderV4(cpuid="C1"))
        assert message[148:180] == bytes(32)
        assert message[180:182] == b"C1"
        assert message[212:] == bytes(6)


class TestParseEitherVersion:
    def test_versions(self):
        assert parse_device_identity(mk().to_bytes()) == mk()
        assert parse_device_identity(mk2(key_id=3).to_bytes()) == mk2(key_id=3)

    def test_committed_vectors(self):
        raw, _ = vector("devid_record_v2")
        rec = parse_device_identity(raw)
        assert isinstance(rec, DeviceIdentityV2)
        assert (rec.signature_algorithm, rec.key_id, rec.signature) == (SignatureAlgorithm.NONE, 0, b"")
        assert rec.verify_crc(raw)

        raw, spec = vector("devid_record_v2_secp384r1")
        rec = parse_device_identity(raw)
        assert rec.signature.hex() == spec["fields"]["signature_hex"]
        assert rec.key_id == 1
        assert rec.verify_crc(raw)
        assert rec.to_bytes() == raw

    @pytest.mark.parametrize("path", sorted(VECTORS.glob("devid_reject_*.json")), ids=lambda p: p.stem)
    def test_rejection_vectors(self, path):
        raw, spec = vector(path.stem)
        if spec["expect"] == "no_record":
            with pytest.raises(ValueError):
                parse_device_identity(raw)
        else:
            assert spec["expect"] == "bad_crc"
            assert not parse_device_identity(raw).verify_crc(raw)

    @pytest.mark.parametrize("data", [b"", bytes(256), b"\xff" * 256, b"JHDEVID\x00\x02"])
    def test_no_record(self, data):
        with pytest.raises(ValueError):
            parse_device_identity(data)
