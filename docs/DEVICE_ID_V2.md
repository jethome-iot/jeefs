# Moving to device.id v2

`device.id` has two record versions. Version 1 carries an ECDSA P-192 or P-256
signature, version 2 a P-384 one. Both are 256 bytes, both live in the file
`device.id`, and both stay valid: a device keeps the version it was written with.
The layout is in [device-identity-v2.md](format/device-identity-v2.md). This page
says what to call. Version 2 needs library version 0.12.0 or newer.

## In what order

1. **Readers first.** A library older than 0.12.0 takes a v2 record for no record at
   all. Update everything that reads `device.id` before the first v2 record is
   written.
2. **Then writers.** Creating a record still gives version 1 unless version 2 is
   asked for by name, so updating the library alone changes nothing on a device.

The library never converts a v1 record into v2. The board header does not change.

## What changes for code that reads v1

- Detection returns `2` for a v2 record. Look at the number before using the v1
  structure: the strings are at the same offsets, the signature is not.
- `SECP384R1` joins the signature algorithms. In Rust an exhaustive `match` over
  `SignatureAlgorithm` needs one more arm.
- Python refuses to write a v1 record whose signature is longer than the 64-byte
  field. It used to write one with a shifted CRC.

Nothing else changes: v1 records are read and written byte for byte as before.

## Reading both versions

| Language | Version | Fields |
|----------|---------|--------|
| C | `jeefs_devid_detect()` returns 1, 2 or -1 | `DeviceIdentityV1` / `DeviceIdentityV2` |
| C++ | `DeviceIdView::detect()` | string accessors for both; `key_id()`, `record_v2()` |
| Python | the type returned by `parse_device_identity()` | attributes of the object |
| Rust | `devid_detect()` returns `Some(1)`, `Some(2)` or `None` | `DeviceIdentityV1::from_bytes()` / `DeviceIdentityV2::from_bytes()` |
| Go | `Record.Version()` after `NewRecord()` | `Record` methods for both; `KeyID()` |

The CRC is a separate check in every language.

```c
int version = jeefs_devid_detect(record, 256);
if (version < 0 || jeefs_devid_verify_crc(record, 256) != 0)
    return -1; /* no record, or a damaged one */
if (version == 2) {
    const DeviceIdentityV2 *id = (const DeviceIdentityV2 *) record;
    /* id->device_serial, id->key_id, id->signature */
} else {
    const DeviceIdentityV1 *id = (const DeviceIdentityV1 *) record;
}
```

```python
from jeefs import DeviceIdentityV2, parse_device_identity

identity = parse_device_identity(record)  # ValueError: no known record
if not identity.verify_crc(record):
    raise ValueError("device.id is damaged")
if isinstance(identity, DeviceIdentityV2):
    print(identity.device_serial, identity.key_id)
```

```rust
use jeefs_header::{devid_detect, devid_verify_crc, DeviceIdentityV1, DeviceIdentityV2};

if !devid_verify_crc(record) {
    return None; // no record, or a damaged one
}
let serial = match devid_detect(record)? {
    1 => DeviceIdentityV1::from_bytes(record)?.device_serial_str(),
    _ => DeviceIdentityV2::from_bytes(record)?.device_serial_str(),
};
```

```go
r, err := jeefs.NewRecord(record)
if err != nil {
    return err
}
if !r.VerifyCRC() {
    return errors.New("device.id is damaged")
}
version, _ := r.Version()
serial, _ := r.String("device_serial")
```

## Writing v2

The order matters. The signature covers the algorithm, the key number, the three
strings and three fields of the board header, so all of them must be final before
the message is built.

1. Write the board header with its `usid`, `cpuid` and `mac`.
2. Create a v2 record, set the strings and `key_id`, and state the algorithm
   `SECP384R1` without a signature.
3. Build the 218 bytes to sign from the header and the record.
4. Sign them with ECDSA P-384 and SHA-384, outside the library. The signature is raw
   `r‖s`, 96 bytes. Most cryptographic libraries return DER, which has to be
   converted.
5. Store the signature and the timestamp, then refresh the CRC.
6. Write the record as the file `device.id`.

| Language | Create | State the algorithm | Message | Store the signature | CRC |
|----------|--------|---------------------|---------|---------------------|-----|
| C | `jeefs_devid_init_version(…, 2)` | `jeefs_devid_set_signature(…, JEEFS_SIG_SECP384R1, NULL, 0)` | `jeefs_devid_signing_bytes()` | `jeefs_devid_set_signature()` | `jeefs_devid_update_crc()` |
| C++ | `DeviceIdBuffer(2)` | `set_signature(JEEFS_SIG_SECP384R1, nullptr, 0)` | `view().signing_bytes(header)` | `set_signature()` | `update_crc()` |
| Python | `DeviceIdentityV2(…)` | `signature_algorithm=` | `signing_bytes(header)` | `signature=` | `to_bytes()` |
| Rust | `devid_init_version(…, 2)` | `devid_set_signature(…, SECP384R1, &[])` | `devid_signing_bytes()` | `devid_set_signature()` | `devid_update_crc()` |
| Go | `InitRecordVersion(…, 2)` | `SetSignatureAlgorithm()` | `RecordSigningBytes()` | `SetSignature()` | `UpdateCRC()` |

The strings, `key_id` and the timestamp are struct fields in C and C++, attributes in
Python, and `SetString()`, `SetKeyID()` and `SetTimestamp()` in Go. The Rust crate has no
setters for them: write the bytes at the offsets of the `DeviceIdentityV2` fields.

```c
uint8_t record[256], message[JEEFS_DEVID_SIGNING_SIZE], signature[96];

jeefs_devid_init_version(record, sizeof(record), 2);
DeviceIdentityV2 *id = (DeviceIdentityV2 *) record;
memcpy(id->device_serial, serial, strlen(serial)); /* at most 32 bytes */
id->key_id = 1;
jeefs_devid_set_signature(record, sizeof(record), JEEFS_SIG_SECP384R1, NULL, 0);
if (jeefs_devid_signing_bytes(header, 256, record, sizeof(record), message, sizeof(message)) < 0)
    return -1; /* for example, the header has no cpuid */

sign_p384_sha384(message, sizeof(message), signature); /* yours */

jeefs_devid_set_signature(record, sizeof(record), JEEFS_SIG_SECP384R1, signature, sizeof(signature));
id->timestamp = now; /* stored little-endian: swap on a big-endian host */
jeefs_devid_update_crc(record, sizeof(record));
```

```python
from jeefs import DeviceIdentityV2, SignatureAlgorithm

identity = DeviceIdentityV2(
    device_model="JetHub-D2",
    device_serial="DSN-2026-000042",
    hw_revision="1.2a",
    key_id=1,
    signature_algorithm=SignatureAlgorithm.SECP384R1,
)
message = identity.signing_bytes(header)  # EEPROMHeaderV3/V4 or the stored bytes
identity.signature = sign_p384_sha384(message)  # yours
identity.timestamp = now
record = identity.to_bytes()
```

```rust
use core::mem::offset_of;
use jeefs_header::{
    devid_init_version, devid_set_signature, devid_signing_bytes, devid_update_crc,
    DeviceIdentityV2, SignatureAlgorithm,
};

let mut record = [0u8; 256];
devid_init_version(&mut record, 2);
let at = offset_of!(DeviceIdentityV2, device_serial);
record[at..at + serial.len()].copy_from_slice(serial); // at most 32 bytes
record[offset_of!(DeviceIdentityV2, key_id)] = 1;
devid_set_signature(&mut record, SignatureAlgorithm::SECP384R1, &[]);
let message = devid_signing_bytes(header, &record)?; // None: for example, no cpuid

let signature = sign_p384_sha384(&message); // yours

devid_set_signature(&mut record, SignatureAlgorithm::SECP384R1, &signature);
let at = offset_of!(DeviceIdentityV2, timestamp);
record[at..at + 8].copy_from_slice(&now.to_le_bytes()); // now: i64
devid_update_crc(&mut record);
```

A signer that holds only the values does not need an EEPROM: in Python a header
object with `usid`, `cpuid` and `mac` is enough. A signer in another language can put
the 218 bytes together itself and compare the result with the vectors
`test-vectors/vectors/devid_signing_v3.json` and `devid_signing_v4.json`. They hold
the field values and, as hex, the header, the record and the message. The public key
in them belongs to the vectors: never trust it anywhere else.

`key_id` tells a verifier with several public keys which one to use, `0` = not
stated. What the numbers mean is up to the caller.

An unsigned v2 record is valid too. In step 2 create the record and set the strings,
but neither the algorithm nor `key_id`; leave out steps 3 and 4; in step 5 store the
timestamp and refresh the CRC.

## Verifying a v2 signature

1. Check the CRC of the header, the file and the record.
2. Build the message from the **stored bytes** of the header and the record: the
   function of the "Message" column, in Python `devid_signing_bytes(header, record)`.
   A record that was parsed and serialized again has its reserved bytes zeroed, and the
   message changes if they were not zero.
3. Take the public key by `key_id` and verify `r‖s` over SHA-384 of the message.
4. Compare the `cpuid` in the header with the identifier read from the chip.

**The signature proves that the record and the header were signed together. It does not
prove that they belong to this device.** Both can be copied to another board, and the
signature stays valid there. Only step 4 shows that the identity belongs to this
device, and it is the caller's to do: the library reads no hardware.

Building the message fails when the header has no `cpuid`: such a signature would be
bound to no chip. An empty `usid` or `mac` passes, and whether to accept one is the
caller's decision. `timestamp` is not covered by the signature.
