// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2023 JetHome. All rights reserved.
 * Author: Viacheslav Bocharov <v@baodeep.com>
 *
 * Pure header parsing API — operates on byte buffers, no I/O dependency.
 * This header does NOT depend on eepromops.h.
 */

#ifndef JEEFS_JEEFS_HEADER_H
#define JEEFS_JEEFS_HEADER_H

#include <stddef.h>
#include <stdint.h>

#include "jeefs_generated.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Detect header version from raw bytes.
 * Needs at least 12 bytes (sizeof(JEEPROMHeaderversion)).
 *
 * @param data  Raw EEPROM data.
 * @param len   Length of data buffer.
 * @return Header version (1, 2, or 3), or -1 on error (bad magic, too short).
 */
int jeefs_header_detect_version(const uint8_t *data, size_t len);

/**
 * Get expected header size for a given version number.
 *
 * @param version  Header version (1, 2, or 3).
 * @return Header size in bytes, or -1 for unknown version.
 */
int jeefs_header_size(int version);

/**
 * Verify CRC32 of a raw header buffer.
 * Automatically detects version and CRC offset.
 *
 * @param data  Raw EEPROM header data.
 * @param len   Length of data buffer (must be >= header size for detected version).
 * @return 0 if CRC is valid, -1 on error (bad magic, bad CRC, too short).
 */
int jeefs_header_verify_crc(const uint8_t *data, size_t len);

/**
 * Calculate and write CRC32 into a raw header buffer.
 * Detects version, computes CRC over appropriate range, writes it in place.
 *
 * @param data  Raw EEPROM header data (modified in place).
 * @param len   Length of data buffer.
 * @return 0 on success, -1 on error.
 */
int jeefs_header_update_crc(uint8_t *data, size_t len);

/**
 * Initialize a raw header buffer with default values for a given version.
 * Sets magic, version, zeros all fields, computes CRC.
 *
 * @param data     Output buffer (must be at least jeefs_header_size(version) bytes).
 * @param len      Length of output buffer.
 * @param version  Header version (1, 2, or 3).
 * @return 0 on success, -1 on error (unknown version, buffer too small).
 */
int jeefs_header_init(uint8_t *data, size_t len, int version);

/*
 * Distinguish a placeholder header from a provisioned one.
 * Returns 1 when a header is detected and every identity byte (offset 12
 * up to the CRC field) is zero — the empty header a first-write claim or
 * jeefs_header_init leaves behind; 0 when detected and populated; -1 when
 * no valid header is detected. Emptiness is independent of CRC validity —
 * verify consistency separately (jeefs_header_verify_crc).
 */
int jeefs_header_is_empty(const uint8_t *data, size_t len);

/*
 * Size of a raw r||s signature for an algorithm of JEEFSSignatureAlgorithm:
 * 0 for NONE, -1 for an algorithm this library does not know.
 */
int jeefs_signature_size(int algorithm);

/* May a layout carry the algorithm? `allowed` is its JEEFS_SIGNATURES_* mask. */
static inline int jeefs_signature_allowed(uint32_t allowed, int algorithm) {
    return algorithm >= 0 && algorithm < 32 && ((allowed >> algorithm) & 1u) != 0;
}

/*
 * Interpret the signature_version byte of a header v3/v4. Returns the
 * algorithm (0 = not signed), or -1 when there is no complete v3/v4 header
 * or the byte names an algorithm this layout may not carry. Detection and
 * CRC verification never look at the byte, so this is where an unknown
 * algorithm becomes an error.
 */
int jeefs_header_signature_algorithm(const uint8_t *data, size_t len);

/*
 * Store an algorithm and its raw r||s signature in a header v3/v4; the rest
 * of the signature field is zeroed. Returns 0 on success. Returns -1 and
 * leaves the buffer untouched when there is no complete v3/v4 header, the
 * layout may not carry the algorithm, or sig_len is not the algorithm's size.
 * The CRC is not refreshed: call jeefs_header_update_crc() when done.
 */
int jeefs_header_set_signature(uint8_t *data, size_t len, int algorithm, const uint8_t *signature, size_t sig_len);

/*
 * Is this a name a caller may pass to a by-name file operation?
 * Returns 1 for 1 to JEEFS_FILE_NAME_LENGTH bytes of printable ASCII
 * (0x20-0x7E, space included), 0 otherwise — the domain
 * docs/format/filesystem-v1.md defines for the name field.
 *
 * It lives here, in the header both library families include, because the
 * rule already existed twice with two different answers: the FS core and
 * the walker each validated the length alone and the ports each filled the
 * gap from their own string type. One rule, one implementation (#116).
 *
 * This validates what a CALLER supplies. Names read back from the medium
 * are reported as they are — enumeration never refuses to list a file
 * because something wrote a name outside the domain.
 */
static inline int jeefs_filename_valid(const char *filename) {
    if (!filename)
        return 0;
    size_t i = 0;
    for (; filename[i] != '\0'; i++) {
        if (i >= JEEFS_FILE_NAME_LENGTH)
            return 0;
        unsigned char c = (unsigned char) filename[i];
        if (c < 0x20 || c > 0x7E)
            return 0;
    }
    return i > 0;
}

#ifdef __cplusplus
}
#endif

#endif // JEEFS_JEEFS_HEADER_H
