// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2023 JetHome. All rights reserved.
 * Author: Viacheslav Bocharov <v@baodeep.com>
 *
 * Pure header parsing — no eepromops dependency.
 */

#include "jeefs_header.h"

#include <string.h>

#include "jeefs_port.h"

#include "jeefs_endian.h"

static uint32_t header_crc32(const uint8_t *data, size_t length) { return jeefs_crc32(data, length); }

int jeefs_header_size(int version) {
    switch (version) {
        case 1:
            return (int) sizeof(JEEPROMHeaderv1);
        case 2:
            return (int) sizeof(JEEPROMHeaderv2);
        case 3:
            return (int) sizeof(JEEPROMHeaderv3);
        case 4:
            return (int) sizeof(JEEPROMHeaderv4);
        default:
            return -1;
    }
}

int jeefs_header_detect_version(const uint8_t *data, size_t len) {
    if (!data || len < sizeof(JEEPROMHeaderversion))
        return -1;

    const JEEPROMHeaderversion *hdr = (const JEEPROMHeaderversion *) data;
    if (strncmp(hdr->magic, JEEFS_MAGIC, JEEFS_MAGIC_LENGTH) != 0)
        return -1;

    int ver = hdr->version;
    if (jeefs_header_size(ver) < 0)
        return -1;

    return ver;
}

int jeefs_header_verify_crc(const uint8_t *data, size_t len) {
    int ver = jeefs_header_detect_version(data, len);
    if (ver < 0)
        return -1;

    int hdr_size = jeefs_header_size(ver);
    if ((int) len < hdr_size)
        return -1;

    /* CRC32 is always the last 4 bytes of the header, stored little-endian */
    size_t crc_offset = (size_t) hdr_size - sizeof(uint32_t);
    uint32_t stored_crc = jeefs_get_le32(data + crc_offset);

    uint32_t calc_crc = header_crc32(data, crc_offset);
    if (calc_crc != stored_crc)
        return -1;

    return 0;
}

int jeefs_header_update_crc(uint8_t *data, size_t len) {
    int ver = jeefs_header_detect_version(data, len);
    if (ver < 0)
        return -1;

    int hdr_size = jeefs_header_size(ver);
    if ((int) len < hdr_size)
        return -1;

    size_t crc_offset = (size_t) hdr_size - sizeof(uint32_t);
    uint32_t calc_crc = header_crc32(data, crc_offset);
    jeefs_put_le32(data + crc_offset, calc_crc);

    return 0;
}

int jeefs_header_init(uint8_t *data, size_t len, int version) {
    int hdr_size = jeefs_header_size(version);
    if (hdr_size < 0 || (int) len < hdr_size)
        return -1;

    memset(data, 0, (size_t) hdr_size);

    /* Set magic and version */
    memcpy(data, JEEFS_MAGIC, JEEFS_MAGIC_LENGTH);
    data[8] = (uint8_t) version;

    /* v3-specific defaults */
    if (version == 3) {
        /* signature_version = NONE, timestamp = 0, signature = zeros — already zeroed */
    }

    /* Compute and write CRC */
    return jeefs_header_update_crc(data, len);
}

int jeefs_header_is_empty(const uint8_t *data, size_t len) {
    int version = jeefs_header_detect_version(data, len);
    if (version < 0)
        return -1;
    int size = jeefs_header_size(version);
    if (size < 0 || (size_t) size > len)
        return -1;
    for (size_t i = 12; i < (size_t) size - 4; i++)
        if (data[i] != 0)
            return 0;
    return 1;
}

int jeefs_signature_size(int algorithm) {
    switch (algorithm) {
        case JEEFS_SIG_NONE:
            return JEEFS_SIG_NONE_SIZE;
        case JEEFS_SIG_SECP192R1:
            return JEEFS_SIG_SECP192R1_SIZE;
        case JEEFS_SIG_SECP256R1:
            return JEEFS_SIG_SECP256R1_SIZE;
        case JEEFS_SIG_SECP384R1:
            return JEEFS_SIG_SECP384R1_SIZE;
        default:
            return -1;
    }
}

/* The algorithms the header in the buffer may carry; 0 when it is not a
 * complete header with a signature field. */
static uint32_t header_signatures(const uint8_t *data, size_t len) {
    int ver = jeefs_header_detect_version(data, len);
    if (ver < 0 || len < (size_t) jeefs_header_size(ver))
        return 0;
    switch (ver) {
        case 3:
            return JEEFS_SIGNATURES_JEEPROMHEADERV3;
        case 4:
            return JEEFS_SIGNATURES_JEEPROMHEADERV4;
        default:
            return 0;
    }
}

int jeefs_header_signature_algorithm(const uint8_t *data, size_t len) {
    uint32_t allowed = header_signatures(data, len);
    if (allowed == 0)
        return -1;
    uint8_t algorithm = data[offsetof(JEEPROMHeaderv4, signature_version)];
    return jeefs_signature_allowed(allowed, algorithm) ? algorithm : -1;
}

int jeefs_header_set_signature(uint8_t *data, size_t len, int algorithm, const uint8_t *signature, size_t sig_len) {
    if (!jeefs_signature_allowed(header_signatures(data, len), algorithm))
        return -1;
    if (sig_len != (size_t) jeefs_signature_size(algorithm) || (sig_len > 0 && !signature))
        return -1;

    /* v3 and v4 share the tail layout; memmove first: the signature may
     * already lie in this very field. */
    uint8_t *field = data + offsetof(JEEPROMHeaderv4, signature);
    if (sig_len > 0)
        memmove(field, signature, sig_len);
    memset(field + sig_len, 0, sizeof(((JEEPROMHeaderv4 *) 0)->signature) - sig_len);
    data[offsetof(JEEPROMHeaderv4, signature_version)] = (uint8_t) algorithm;
    return 0;
}
