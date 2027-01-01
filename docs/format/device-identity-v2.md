# DeviceIdentityV2 (256 bytes)

The device identity record with an ECDSA P-384 signature. It is stored the
same way as [DeviceIdentityV1](device-identity-v1.md): a self-contained
256-byte record, kept as the reserved file `device.id` of a JEEFS filesystem
([filesystem-v1.md](filesystem-v1.md)).

A P-384 signature takes 96 bytes and the v1 field holds 64, so v2 moves the
start of the signature from offset 180 to 148 at the expense of the reserve.
Everything before the reserve, the `timestamp` and the `crc32` stay where they
are in v1.

v2 also defines **which bytes are signed**: the model, the serial number and the
hardware revision are covered, together with the identifiers in the header of
the board that carries the record.

v1 stays valid. A device that carries v1 keeps it; the library never converts
one into the other.

## Record layout

<!-- STRUCT: DeviceIdentityV2 -->
<!-- SIZE: 256 -->
<!-- CRC_FIELD: crc32 -->
<!-- CRC_COVERAGE: 0-251 -->
<!-- SIGNATURES: NONE, SECP384R1 -->

| Offset  | Size | Field             | Type        | Endianness    | Description                                |
|---------|------|-------------------|-------------|---------------|--------------------------------------------|
| 0-7     | 8    | magic             | char[8]     | -             | "JHDEVID\0" (null-terminated string)       |
| 8       | 1    | record_version    | uint8_t     | -             | Record version = 2                         |
| 9       | 1    | signature_version | uint8_t     | -             | Signature algorithm: 0 or 3                |
| 10      | 1    | key_id            | uint8_t     | -             | Signing key number, 0 = not stated         |
| 11      | 1    | reserved1         | uint8_t     | -             | Reserved (zero)                            |
| 12-43   | 32   | device_model      | char[32]    | -             | Device model name (bounded string)         |
| 44-75   | 32   | device_serial     | char[32]    | -             | Device serial number (bounded string)      |
| 76-91   | 16   | hw_revision       | char[16]    | -             | Device hardware revision (bounded string)  |
| 92-93   | 2    | flags             | uint16_t    | little-endian | Flags: all bits reserved                   |
| 94-147  | 54   | reserved2         | uint8_t[54] | -             | Reserved for future use (zeros)            |
| 148-243 | 96   | signature         | uint8_t[96] | -             | ECDSA P-384 signature (r‖s)                |
| 244-251 | 8    | timestamp         | int64_t     | little-endian | Record creation/signing time (Unix s)      |
| 252-255 | 4    | crc32             | uint32_t    | little-endian | CRC32 of bytes 0-251                       |

- The string fields, `flags`, the reserved bytes, `timestamp` and the CRC follow
  the rules of [v1](device-identity-v1.md): bounded printable ASCII strings;
  reserved bytes and flags are written as zero and ignored on read.
- `signature_version` is `0` (not signed, the signature field is all zeros) or
  `3` (`SECP384R1`). Any other value is a parse error, also the P-192 and P-256
  values that are valid in v1. `3` is in turn an error in v1 and in the board
  headers, whose 64-byte fields cannot hold the signature.
- `key_id` tells a verifier that holds several public keys which one to use, so
  that the signing key can be replaced. The library stores and returns the
  number as it is: it gives the numbers no meaning and no value is an error. `0`
  means the number is not stated.
- `signature` is `r` followed by `s`, 48 bytes each, big-endian, padded with
  leading zeros. It is not DER.

## Signed bytes

<!-- CONSTANTS -->

| Name               | Value | Type | Description                                      |
|--------------------|-------|------|--------------------------------------------------|
| DEVID_SIGNING_SIZE | 218   | int  | Size of the message a DeviceIdentityV2 signature covers |

The signed message is 218 bytes, two spans copied as they are stored:

| Message bytes | Source                            | Contents                                       |
|---------------|-----------------------------------|------------------------------------------------|
| 0-147         | the record, bytes 0-147           | everything before the signature                |
| 148-179       | the board header, bytes 108-139   | `usid`                                         |
| 180-211       | the board header, bytes 140-171   | `cpuid`                                        |
| 212-217       | the board header, bytes 172-177   | `mac`                                          |

The header is the v3 or v4 header of the same EEPROM; both have these fields at
the same offsets. Strings enter the message zero-padded to the full field and in
the case they are stored in, the MAC as 6 raw bytes, with no separators.

The signature is ECDSA over the curve secp384r1 with SHA-384 of the message. The
library returns the message and does no cryptography: hashing, signing and
verifying are the caller's.

- **Why the header is part of the message.** The record itself holds nothing
  that ties it to a particular device. Signed alone, a valid record could be
  copied to any other board and would still verify.
- **A header without a `cpuid` is an error.** The field is missing when its first
  byte is `0x00` or `0xFF`. Without it the signature would be bound to no chip.
  `usid` and `mac` may be empty; whether that is acceptable is the caller's
  decision.
- **Not signed:** `timestamp`, both CRCs, and the board name, version, serial
  number and `fs_version` of the header. A changed `timestamp` goes unnoticed by
  the signature.
- Changing the model, serial number, revision or `key_id` in the record, or the
  `usid`, `cpuid` or `mac` in the header, requires a new signature.

## Writing a signed record

1. Write the board header with its final `usid`, `cpuid` and `mac`.
2. Fill 256 bytes with zeros. Set the magic, `record_version = 2`,
   `signature_version = 3` and `key_id`.
3. Write `device_model`, `device_serial` and `hw_revision`.
4. Build the 218-byte message from the header and the record. The algorithm and
   the key number are signed too, so they must already be in place.
5. Sign SHA-384 of the message with the P-384 key. Write `r‖s` to bytes 148-243.
6. Write `timestamp`, then the CRC32 of bytes 0-251 to bytes 252-255.
7. Store the record as the file `device.id`.

For an unsigned record leave `signature_version`, `key_id` and the signature zero
and skip steps 4 and 5.

## Reading and verifying a record

1. Read the board header and check its CRC32.
2. Read the file `device.id` and check the CRC32 of its data.
3. Check the magic. `record_version` selects the layout: 1 is
   [v1](device-identity-v1.md), 2 is this page, any other value is an error.
4. Check that `signature_version` is 0 or 3, then the CRC32 of the record.
5. To verify the signature, take the 218-byte message from the stored bytes, take
   the public key that `key_id` names, and verify `r‖s` over SHA-384 of the
   message. Use the bytes as read: a record that was parsed and serialized again
   has its reserved bytes zeroed, which changes the message if they were not zero.
6. Compare the `cpuid` of the header with the identifier read from the chip
   itself.

Step 6 is what ties the identity to the device. A valid signature proves only that
this record and this header were signed together. Both can be copied to another
board, and the signature stays valid there; the chip's own identifier does not.
