# EEPROM Format Specification

> **NOTE:** The canonical machine-parseable specifications are in [`docs/format/`](docs/format/).
> These are used by the code generator (`tools/jeefs_codegen/`) to produce C structs and Python constants.
> This file is maintained as a human-readable overview.
>
> - [Header v4 (256B, board-scoped, current)](docs/format/header-v4.md)
> - [Header v3 (256B, fielded production)](docs/format/header-v3.md)
> - [Header v2 (256B, obsolete)](docs/format/header-v2.md)
> - [Header v1 (512B, obsolete)](docs/format/header-v1.md)
> - [Device identity record (256B, device.id file)](docs/format/device-identity-v1.md)
> - [Meter calibration file (JSON, meter.cal)](docs/format/meter-calibration-v1.md)
> - [Common properties, constants, enums](docs/format/header-common.md)
> - [Filesystem v1 (file storage format)](docs/format/filesystem-v1.md)

## Overview

Human-readable overview of the JEEFS formats; the machine-parseable specs in `docs/format/` are canonical and feed the code generator.

Each board EEPROM carries a structured **board-scoped** header followed by optional file system data. Four header versions exist: **v4** is current (explicitly board-scoped), **v3** is the fielded production format; **v1/v2 are obsolete** — never written anew, kept parseable and available as a basis for future formats. **Device** identity lives in the `device.id` record, not in headers (RFC #26).

### Common Properties (All Versions)

- **Byte order:** All multi-byte fields are **little-endian**
- **Magic:** `"JETHOME\0"` = bytes `4A 45 54 48 4F 4D 45 00` (8 bytes, null-terminated)
- **CRC32:** IEEE 802.3 polynomial `0xEDB88320` (same as zlib `crc32()`)
- **Packing:** No padding — all structs use `#pragma pack(push, 1)` / `__attribute__((packed))`
- **Empty bytes:** inside structures empty/reserved is `0x00`; erased medium reads `0xFF` — the unwritten-slot heuristic accepts both (see docs/format/header-common.md)
- **String fields:** `boardname`/`boardversion` null-terminated; `serial`/`usid`/`cpuid` bounded (printable ASCII, all 32 bytes usable, NUL optional at full length — RFC #13)

---

## JEEPROMHeaderv3 (256 bytes) — Current

| Offset    | Size  | Field             | Description                                    |
|-----------|-------|-------------------|------------------------------------------------|
| 0-7       | 8     | magic             | "JETHOME\0" (null-terminated string)           |
| 8         | 1     | version           | Version = 3                                    |
| 9         | 1     | signature_version | Signature algorithm (see table below)          |
| 10        | 1     | fs_version        | Filesystem version: 0 = none, 1 = current      |
| 11        | 1     | header_reserved   | Reserved (zeros)                               |
| 12-43     | 32    | boardname         | Board name (e.g. "JXD-CPU-E1ETH")              |
| 44-75     | 32    | boardversion      | Board version (e.g. "1.3")                     |
| 76-107    | 32    | serial            | Device serial number                           |
| 108-139   | 32    | usid              | Internal device identifier, USID |
| 140-171   | 32    | cpuid             | CPU ID / factory MAC                           |
| 172-177   | 6     | mac               | MAC address (6 raw bytes)                      |
| 178-179   | 2     | reserved2         | Reserved for extended MAC                      |
| 180-243   | 64    | signature         | ECDSA signature (size depends on algorithm)    |
| 244-251   | 8     | timestamp         | Unix timestamp (int64, little-endian)          |
| 252-255   | 4     | crc32             | CRC32 of bytes 0-251 (little-endian uint32)    |

## Signature Storage

**Device signature is now stored in EEPROM** (not in eFUSE BLK1+BLK2).

This provides several benefits:
- **Unified programming**: Identity and signature programmed in single step
- **Freed eFUSE blocks**: BLK1+BLK2 now available for future use
- **Simpler workflow**: No separate signature burn step

### Signature Algorithms

| Value | Algorithm          | Curve     | Signature Size | Notes                      |
|-------|--------------------|-----------|----------------|----------------------------|
| 0     | None               | -         | 0 bytes        | No signature               |
| 1     | ECDSA secp192r1    | NIST P-192| 48 bytes (r||s)| Legacy, 96-bit security    |
| 2     | ECDSA secp256r1    | NIST P-256| 64 bytes (r||s)| Current, 128-bit security  |
| 3     | ECDSA secp384r1    | NIST P-384| 96 bytes (r||s)| `device.id` v2 only, an error in a header |

### Signature Field Layout

- **Offset 9**: Signature algorithm version (see table above)
- **Offset 180-243**: Signature field (64 bytes total)
  - **secp192r1 (v1)**: bytes 180-227 used (48 bytes), bytes 228-243 are zeros
  - **secp256r1 (v2)**: bytes 180-243 fully used (64 bytes)

### CRC32 Coverage

CRC32 covers bytes **0-251**, which includes the signature and timestamp.
This ensures any corruption in the signature area is detected.

## Version History

### Version 3 (Current) - v2-based layout with signature

- Based on v2 layout for field sizes
- **signature**: 64 bytes at offset 180 (replaces reserved3)
- **signature_version**: 1 byte at offset 9 (replaces reserved1[0])
- **timestamp**: int64 LE at offset 244
- **CRC32**: covers bytes 0-251

---

## JEEPROMHeaderv2 (256 bytes)

| Offset    | Size  | Field             | Endianness    | Description                          |
|-----------|-------|-------------------|---------------|--------------------------------------|
| 0-7       | 8     | magic             | -             | "JETHOME\0"                          |
| 8         | 1     | version           | -             | Version = 2                          |
| 9-11      | 3     | reserved1         | -             | Reserved (zeros)                     |
| 12-43     | 32    | boardname         | -             | Board name, null-terminated          |
| 44-75     | 32    | boardversion      | -             | Board version, null-terminated       |
| 76-107    | 32    | serial            | -             | Device serial number                 |
| 108-139   | 32    | usid              | -             | Internal device identifier, USID |
| 140-171   | 32    | cpuid             | -             | CPU ID                               |
| 172-177   | 6     | mac               | -             | MAC address (6 raw bytes)            |
| 178-179   | 2     | reserved2         | -             | Reserved for extended MAC             |
| 180-251   | 72    | reserved3         | -             | Reserved for future use              |
| 252-255   | 4     | crc32             | little-endian | CRC32 of bytes 0-251                 |

## JEEPROMHeaderv1 (512 bytes) — Legacy

| Offset    | Size  | Field             | Endianness    | Description                          |
|-----------|-------|-------------------|---------------|--------------------------------------|
| 0-7       | 8     | magic             | -             | "JETHOME\0"                          |
| 8         | 1     | version           | -             | Version = 1                          |
| 9-11      | 3     | reserved1         | -             | Reserved (zeros)                     |
| 12-43     | 32    | boardname         | -             | Board name, null-terminated          |
| 44-75     | 32    | boardversion      | -             | Board version, null-terminated       |
| 76-107    | 32    | serial            | -             | Device serial number                 |
| 108-139   | 32    | usid              | -             | Internal device identifier, USID |
| 140-171   | 32    | cpuid             | -             | CPU ID                               |
| 172-177   | 6     | mac               | -             | MAC address (6 raw bytes)            |
| 178-179   | 2     | reserved2         | -             | Reserved for extended MAC             |
| 180-211   | 32    | modules           | little-endian | 16 x uint16_t module IDs             |
| 212-507   | 296   | reserved3         | -             | Reserved for future use              |
| 508-511   | 4     | crc32             | little-endian | CRC32 of bytes 0-507                 |

## Data Sources

### Board Information

**boardname** and **boardversion** are extracted from device module composition:

- Look for module with type `"cpu"` or `"mainboard"` in device modules
- Format: `"{series_name}-{model_name}"` (e.g. "JXD-CPU-E1ETH")
- Version from module `revision` field (e.g. "1.3")

### Device Identifiers

All device identifiers come from test context:

- **serial**: Assigned during testing (from batch allocation)
- **usid**: internal identifier assigned during production. Physical storage
  is platform-dependent: eFuse when capacity permits (for example, JetHub H1),
  or another location. The header field is independent of that storage.
- **cpuid**: CPU ID / factory MAC (read from device)
- **mac**: Primary MAC address (programmed in eFuse)
- **signature**: ECDSA signature (from signature service CSV/API)
- **timestamp**: Current Unix time when EEPROM is programmed

## Testing Workflow

EEPROM programming includes signature and happens **AFTER** identifiers are available:

```
1. ReadCPUIDTest
   ↓ Reads CPUID from device

2. AllocateIdentifiers
   ↓ Gets serial, USID, MACs, signature from service

3. ProgramEFuseTest
   ↓ Programs custom MAC to eFuse (signature NOT in eFuse!)

4. ESP32ProgramEEPROM
   ↓ Programs EEPROM with complete identity + signature
```

**Note**: Signature is now in EEPROM, not eFUSE. BLK1+BLK2 are free.

## Programming Method: Partition Flash

### Concept

Specialized **eeprom-programmer** firmware reads EEPROM data from a flash partition:

```
┌─────────────────────────────────────────┐
│  ESP32 Flash Memory                      │
├─────────────────────────────────────────┤
│  0x00000  Bootloader                     │
│  0x10000  eeprom-programmer firmware     │
│  0x3F0000 eeprom_data partition (4KB)    │  ← EEPROM header + signature
└─────────────────────────────────────────┘
           ↓
      I2C EEPROM (256 bytes)
```

### Performance

**First device in session:** ~7-8 minutes (builds firmware)
**Subsequent devices:** ~3 seconds (only flash data partition)

## Implementation

### C Structure (eeprom_gen.c)

```c
typedef struct __attribute__((packed)) {
    char     magic[8];               // 8 bytes  (offset 0-7)
    uint8_t  version;                // 1 byte   (offset 8)       = 3
    uint8_t  signature_version;      // 1 byte   (offset 9)
    uint8_t  fs_version;             // 1 byte   (offset 10)      0 = no filesystem
    uint8_t  header_reserved;        // 1 byte   (offset 11)
    char     boardname[32];          // 32 bytes (offset 12-43)
    char     boardversion[32];       // 32 bytes (offset 44-75)
    uint8_t  serial[32];             // 32 bytes (offset 76-107)
    uint8_t  usid[32];               // 32 bytes (offset 108-139)
    uint8_t  cpuid[32];              // 32 bytes (offset 140-171)
    uint8_t  mac[6];                 // 6 bytes  (offset 172-177)
    uint8_t  reserved2[2];           // 2 bytes  (offset 178-179)
    uint8_t  signature[64];          // 64 bytes (offset 180-243)
    int64_t  timestamp;              // 8 bytes  (offset 244-251)
    uint32_t crc32;                  // 4 bytes  (offset 252-255)
} JEEPROMHeaderv3; // sizeof = 256 bytes
```

### Python Library

Package: `python/jeefs/` in this repository (`pip install jeefs`)

```python
from jeefs import EEPROMHeaderV3, SignatureAlgorithm

header = EEPROMHeaderV3(
    boardname="JXD-CPU-E1ETH",
    boardversion="1.3",
    serial="SN-2024-001",
    usid="1234567890ABCDEF",
    cpuid="AA:BB:CC:DD:EE:FF",
    mac="F0:57:8D:01:00:00",
    signature=sig_bytes,
    signature_algorithm=SignatureAlgorithm.SECP256R1,
)
binary = header.to_bytes()       # 256-byte header
image = header.to_partition_image()  # 4KB partition image
parsed = EEPROMHeaderV3.from_bytes(binary)  # Parse back
```

### CRC32 Calculation

CRC32 is calculated over bytes 0-251 (includes signature and timestamp):

```python
import binascii
import struct

# Calculate CRC32 of bytes 0-251
crc32_value = binascii.crc32(bytes(eeprom[0:252])) & 0xFFFFFFFF

# Pack as little-endian uint32 at offset 252
struct.pack_into("<I", eeprom, 252, crc32_value)
```

## Device Identity Record (device.id)

**Device** identity (model, serial, hardware revision) never lives in headers —
it is a self-contained 256-byte signed record
(magic `"JHDEVID\0"`, own record_version and CRC32) stored as the reserved
JEEFS file **`device.id`**. There are two record versions:

- **DeviceIdentityV1** carries a P-192 or P-256 signature. Its tail
  (signature @ 180, timestamp @ 244, crc32 @ 252, coverage 0-251) is
  byte-identical to header v3.
- **DeviceIdentityV2** carries a P-384 signature (96 bytes @ 148) and `key_id`,
  the number of the signing key (byte 10). The signature covers 218 bytes: the
  record up to the signature and the `usid`, `cpuid` and `mac` of the board
  header, so that the record alone, copied to another board, does not verify
  there.

Version 1 stays valid; neither is converted into the other. All three string
fields are bounded; reserved space is zeroed by writers and ignored by
readers; unknown `record_version`/`signature_version` values are parse
errors. Canonical specs: [device-identity-v1.md](docs/format/device-identity-v1.md),
[device-identity-v2.md](docs/format/device-identity-v2.md); what to call is in
[docs/DEVICE_ID_V2.md](docs/DEVICE_ID_V2.md);
parsers exist in C (`jeefs_devid.h`), C++ (`DeviceIdView`/`DeviceIdBuffer`),
Python (`jeefs.DeviceIdentityV1`/`V2`), Rust (`devid_*` + accessors) and Go
(`NewRecord`).

## Meter Calibration File (meter.cal)

The factory calibration of an energy meter's measuring board is the JSON
file **`meter.cal`** in the JEEFS filesystem of that board's EEPROM, at most
2048 bytes, guarded by the JEEFS file CRC32. A required `format_version`
key in the root selects the format; `board_serial` repeats the board
header's serial and binds the file to the board. The file covers the board
and its metering chip only: current gains are stated against the secondary
current at the board input (`i_scale_ratio`), so the current transformer of
each channel is configured in the firmware. Version 1 defines the
ATM90E32AS body (per-phase gain, offset, energy-gain and phase register
codes). Canonical spec, with the write and read procedures:
[meter-calibration-v1.md](docs/format/meter-calibration-v1.md); JSON Schema:
[meter-calibration-v1.schema.json](docs/format/meter-calibration-v1.schema.json).

## Verification

After EEPROM programming, device firmware should:

1. Read EEPROM header
2. Verify magic = "JETHOME\0"
3. Verify version == 3
4. Calculate CRC32 of bytes 0-251
5. Compare with stored CRC32 at offset 252
6. Read signature_version at offset 9
7. Read signature at offset 180 (48 bytes for v1, 64 bytes for v2)

If CRC32 mismatch → EEPROM corrupted or not programmed

## Cross-Verification

C and Python implementations are verified to produce identical output:

```bash
# Build C shared library
gcc -shared -fPIC -o tests/libeeprom_gen.so tests/eeprom_gen.c

# Run Python tests (includes cross-verification with C)
pytest tests/test_eeprom_header.py -v
```
