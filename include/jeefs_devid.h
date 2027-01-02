// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2026 JetHome. All rights reserved.
 * Author: Viacheslav Bocharov <v@baodeep.com>
 *
 * Pure device identity record API — byte-buffer operations, no I/O.
 * The record is a self-contained 256-byte blob in one of two versions
 * (docs/format/device-identity-v1.md, device-identity-v2.md); the header
 * entry points gate on the JETHOME magic, so the record gets its own
 * parallel module.
 */

#ifndef JEEFS_JEEFS_DEVID_H
#define JEEFS_JEEFS_DEVID_H

#include <stddef.h>
#include <stdint.h>

#include "jeefs_generated.h"

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Detect a device identity record in the buffer.
 * Returns the record_version on success: 1 for DeviceIdentityV1, 2 for
 * DeviceIdentityV2. Returns -1 when the buffer is too short, the magic does
 * not match, the record_version is unknown, or the signature_version is not
 * one this record version may carry. An all-0x00/0xFF buffer fails the
 * magic check — "no record", not "corrupt". Choose the struct by the
 * returned version: the signature lies at a different offset in each.
 */
int jeefs_devid_detect(const uint8_t *data, size_t len);

/*
 * Verify the record CRC32 (bytes 0-251, IEEE 802.3).
 * Returns 0 when valid, -1 on detect failure, short buffer or mismatch.
 */
int jeefs_devid_verify_crc(const uint8_t *data, size_t len);

/*
 * Recalculate and store the record CRC32.
 * Returns 0 on success, -1 on detect failure or short buffer.
 */
int jeefs_devid_update_crc(uint8_t *data, size_t len);

/*
 * Initialize an empty DeviceIdentityV1: zero fill, magic,
 * record_version = 1, signature_version = NONE, CRC. Returns 0 on success,
 * -1 when the buffer is shorter than the record.
 */
int jeefs_devid_init(uint8_t *data, size_t len);

/*
 * The same for the record version named. Returns -1 for an unknown version
 * too.
 */
int jeefs_devid_init_version(uint8_t *data, size_t len, int record_version);

/*
 * Store an algorithm of JEEFSSignatureAlgorithm and its raw r||s signature;
 * the rest of the signature field is zeroed. With sig_len 0 only the
 * algorithm is stored and the field is zeroed: a record states its algorithm
 * before the message to sign is built.
 * Returns 0 on success. Returns -1 and leaves the buffer untouched when it
 * holds no record, the record version may not carry the algorithm, or
 * sig_len is neither 0 nor the algorithm's size. The CRC is not refreshed:
 * call jeefs_devid_update_crc() when done.
 */
int jeefs_devid_set_signature(uint8_t *data, size_t len, int algorithm, const uint8_t *signature, size_t sig_len);

/*
 * Build the message a DeviceIdentityV2 signature covers: bytes 0-147 of the
 * record followed by the usid, cpuid and mac fields of the board header
 * v3/v4 from the same EEPROM. Signer and verifier hash it with SHA-384; the
 * library does no cryptography.
 * `out` must not overlap the inputs. Returns JEEFS_DEVID_SIGNING_SIZE, or -1
 * when there is no complete header v3/v4, the record is not a
 * DeviceIdentityV2 with signature_version SECP384R1, the header has no cpuid
 * (the signature would be bound to no chip), or `out` is too small.
 * The CRCs are not checked: verify both before trusting what was read.
 */
int jeefs_devid_signing_bytes(const uint8_t *header, size_t header_len, const uint8_t *record, size_t record_len,
                              uint8_t *out, size_t out_len);

#ifdef __cplusplus
}
#endif

#endif // JEEFS_JEEFS_DEVID_H
