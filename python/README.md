# JEEFS Header — Python Package

Pure Python library for the JEEFS EEPROM format used across JetHome
devices. `EEPROMHeaderV4` is the current board header and `EEPROMHeaderV3`
the fielded production one; constants and field offsets for every version
(v1-v4) live in `jeefs.constants`. `DeviceIdentityV1` and `DeviceIdentityV2`
handle the signed `device.id` record, and `build_image` / `parse_image` assemble and read a
whole EEPROM image for provisioning tooling. No native dependencies.

## Installation

```bash
pip install jeefs
```

## Dependencies

- Python >= 3.10
- No external runtime dependencies (uses stdlib `struct`, `binascii`)

## Building / Development

```bash
cd python
uv venv .venv && uv pip install -e ".[test]"
.venv/bin/python -m pytest tests/ -v
```

## API

### `EEPROMHeaderV3` — main dataclass

```python
from jeefs.header import EEPROMHeaderV3
```

#### Creating a header

```python
header = EEPROMHeaderV3(
    boardname="JetHub-D1p",
    boardversion="2.0",
    serial="SN-2024-001",
    mac="F0:57:8D:01:02:03",
)
binary = header.to_bytes()  # 256-byte binary
```

#### Parsing from binary

```python
header = EEPROMHeaderV3.from_bytes(raw_data)
print(header.boardname)   # "JetHub-D1p"
print(header.mac)         # "F0:57:8D:01:02:03"
print(header.serial)      # "SN-2024-001"
```

#### CRC verification

```python
# Instance method
header = EEPROMHeaderV3.from_bytes(data)
is_valid = header.verify_crc(data)

# Static method (no instance needed)
is_valid = EEPROMHeaderV3.verify_crc_static(data)
```

#### Validation

```python
errors = header.validate()
if errors:
    print("Invalid:", errors)
```

#### Partition image

```python
image = header.to_partition_image()  # 4096-byte flash image
```

### Fields

| Field | Type | Description |
|-------|------|-------------|
| `boardname` | `str` | Board name (max 31 chars) |
| `boardversion` | `str` | Board version (max 31 chars) |
| `serial` | `str` | Serial number (max 31 chars) |
| `usid` | `str` | Internal device identifier, USID (platform-dependent storage) |
| `cpuid` | `str` | CPU ID |
| `mac` | `str` | MAC address ("AA:BB:CC:DD:EE:FF") |
| `signature` | `bytes` | ECDSA signature (raw r\|\|s) |
| `signature_algorithm` | `SignatureAlgorithm` | NONE / SECP192R1 / SECP256R1 |
| `timestamp` | `int \| None` | Unix timestamp, written verbatim (0/None serialize as 0) |

### `SignatureAlgorithm` enum

```python
from jeefs.constants import SignatureAlgorithm

SignatureAlgorithm.NONE       # 0
SignatureAlgorithm.SECP192R1  # 1 (48-byte signature)
SignatureAlgorithm.SECP256R1  # 2 (64-byte signature)
SignatureAlgorithm.SECP384R1  # 3 (96-byte signature, DeviceIdentityV2 only)
```

### `device.id` records

```python
from jeefs import DeviceIdentityV2, parse_device_identity

identity = parse_device_identity(raw)  # DeviceIdentityV1 or DeviceIdentityV2
if not identity.verify_crc(raw):
    raise ValueError("device.id is damaged")
if isinstance(identity, DeviceIdentityV2):
    print(identity.key_id, identity.signature_algorithm)  # SECP384R1, or NONE: not signed
```

`DeviceIdentityV2.signing_bytes(header)` and `devid_signing_bytes(header, record)`
build the message a version 2 signature covers; signing and verifying are the
caller's. Steps and examples:
[Moving to device.id v2](https://github.com/jethome-iot/jeefs/blob/master/docs/DEVICE_ID_V2.md).

### Constants

```python
from jeefs.constants import (
    EEPROM_MAGIC,          # b"JETHOME\x00"
    EEPROM_HEADER_SIZE,    # 256
    EEPROM_FIELDS,         # dict of {field: (offset, size)}
    EEPROM_CRC_COVERAGE,   # 252
    EEPROM_PARTITION_SIZE,  # 4096
)
```

## Usage example

See [examples/python/read_header.py](https://github.com/jethome-iot/jeefs/blob/master/examples/python/read_header.py) — reads an EEPROM binary, prints version, CRC status, board name, MAC address, and full v3 fields.

## Testing

```bash
cd python
python -m pytest tests/ -v
```

## Format specification

- [Header common properties](https://github.com/jethome-iot/jeefs/blob/master/docs/format/header-common.md)
- [Header v3](https://github.com/jethome-iot/jeefs/blob/master/docs/format/header-v3.md)
- [Device identity v1](https://github.com/jethome-iot/jeefs/blob/master/docs/format/device-identity-v1.md),
  [v2](https://github.com/jethome-iot/jeefs/blob/master/docs/format/device-identity-v2.md)
- [Full format spec](https://github.com/jethome-iot/jeefs/blob/master/EEPROM_FORMAT.md)
