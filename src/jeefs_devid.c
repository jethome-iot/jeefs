// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2026 JetHome. All rights reserved.
 * Author: Viacheslav Bocharov <v@baodeep.com>
 *
 * Pure device identity record operations (v1, v2) — no I/O dependency.
 */

#include "jeefs_devid.h"

#include <stddef.h>
#include <string.h>

#include "jeefs_endian.h"
#include "jeefs_header.h"
#include "jeefs_port.h"

/* Both record versions have the same size and the same CRC position. */
#define DEVID_SIZE sizeof(DeviceIdentityV1)
#define DEVID_CRC_OFFSET (DEVID_SIZE - sizeof(uint32_t))

/* The signed message: the record up to its signature, then the adjacent
 * usid, cpuid and mac fields of the board header (the same offsets in v3
 * and v4). */
#define SIGNED_RECORD_SIZE offsetof(DeviceIdentityV2, signature)
#define SIGNED_HEADER_OFFSET offsetof(JEEPROMHeaderv4, usid)
#define SIGNED_HEADER_SIZE (offsetof(JEEPROMHeaderv4, reserved2) - SIGNED_HEADER_OFFSET)

_Static_assert(sizeof(DeviceIdentityV2) == sizeof(DeviceIdentityV1), "record versions differ in size");
_Static_assert(SIGNED_RECORD_SIZE + SIGNED_HEADER_SIZE == JEEFS_DEVID_SIGNING_SIZE, "signed message size");
_Static_assert(offsetof(JEEPROMHeaderv3, usid) == SIGNED_HEADER_OFFSET, "header v3 usid offset");
_Static_assert(offsetof(JEEPROMHeaderv3, cpuid) == offsetof(JEEPROMHeaderv4, cpuid), "header v3 cpuid offset");
_Static_assert(offsetof(JEEPROMHeaderv3, mac) == offsetof(JEEPROMHeaderv4, mac), "header v3 mac offset");

/* The algorithms a record version may carry; 0 for an unknown version. */
static uint32_t record_signatures(int record_version) {
    switch (record_version) {
        case 1:
            return JEEFS_SIGNATURES_DEVICEIDENTITYV1;
        case 2:
            return JEEFS_SIGNATURES_DEVICEIDENTITYV2;
        default:
            return 0;
    }
}

int jeefs_devid_detect(const uint8_t *data, size_t len) {
    if (!data || len < DEVID_SIZE)
        return -1;

    if (memcmp(data, JEEFS_DEVID_MAGIC, JEEFS_MAGIC_LENGTH) != 0)
        return -1;

    // An unknown record_version, or a signature_version this record version
    // may not carry, is a parse error — no forward-compatibility guessing
    // (spec).
    uint8_t record_version = data[8];
    uint8_t signature_version = data[9];
    if (!jeefs_signature_allowed(record_signatures(record_version), signature_version))
        return -1;

    return record_version;
}

int jeefs_devid_verify_crc(const uint8_t *data, size_t len) {
    if (jeefs_devid_detect(data, len) < 0)
        return -1;

    uint32_t stored = jeefs_get_le32(data + DEVID_CRC_OFFSET);
    uint32_t calc = jeefs_crc32(data, DEVID_CRC_OFFSET);
    return stored == calc ? 0 : -1;
}

int jeefs_devid_update_crc(uint8_t *data, size_t len) {
    if (jeefs_devid_detect(data, len) < 0)
        return -1;

    uint32_t calc = jeefs_crc32(data, DEVID_CRC_OFFSET);
    jeefs_put_le32(data + DEVID_CRC_OFFSET, calc);
    return 0;
}

int jeefs_devid_init(uint8_t *data, size_t len) { return jeefs_devid_init_version(data, len, 1); }

int jeefs_devid_init_version(uint8_t *data, size_t len, int record_version) {
    if (!data || len < DEVID_SIZE || record_signatures(record_version) == 0)
        return -1;

    memset(data, 0, DEVID_SIZE);
    memcpy(data, JEEFS_DEVID_MAGIC, JEEFS_MAGIC_LENGTH);
    data[8] = (uint8_t) record_version;
    // signature_version = NONE, reserved/flags = zeros (writers MUST zero)
    return jeefs_devid_update_crc(data, len);
}

int jeefs_devid_set_signature(uint8_t *data, size_t len, int algorithm, const uint8_t *signature, size_t sig_len) {
    int record_version = jeefs_devid_detect(data, len);
    if (record_version < 0 || !jeefs_signature_allowed(record_signatures(record_version), algorithm))
        return -1;
    if (sig_len != 0 && (!signature || sig_len != (size_t) jeefs_signature_size(algorithm)))
        return -1;

    size_t offset = offsetof(DeviceIdentityV1, signature);
    if (record_version == 2)
        offset = offsetof(DeviceIdentityV2, signature);
    /* The signature field ends where the timestamp starts, in both versions.
     * memmove first: the signature may already lie in this very field. */
    size_t field_size = offsetof(DeviceIdentityV1, timestamp) - offset;
    if (sig_len != 0)
        memmove(data + offset, signature, sig_len);
    memset(data + offset + sig_len, 0, field_size - sig_len);
    data[9] = (uint8_t) algorithm;
    return 0;
}

int jeefs_devid_signing_bytes(const uint8_t *header, size_t header_len, const uint8_t *record, size_t record_len,
                              uint8_t *out, size_t out_len) {
    int header_version = jeefs_header_detect_version(header, header_len);
    if ((header_version != 3 && header_version != 4) || header_len < sizeof(JEEPROMHeaderv4))
        return -1;
    if (jeefs_devid_detect(record, record_len) != 2 || record[9] != JEEFS_SIG_SECP384R1)
        return -1;
    if (!out || out_len < JEEFS_DEVID_SIGNING_SIZE)
        return -1;

    /* Without a cpuid the signature would be bound to no chip. */
    uint8_t cpuid0 = header[offsetof(JEEPROMHeaderv4, cpuid)];
    if (cpuid0 == JEEFS_EMPTYBYTE || cpuid0 == JEEFS_ERASEDBYTE)
        return -1;

    memcpy(out, record, SIGNED_RECORD_SIZE);
    memcpy(out + SIGNED_RECORD_SIZE, header + SIGNED_HEADER_OFFSET, SIGNED_HEADER_SIZE);
    return JEEFS_DEVID_SIGNING_SIZE;
}
