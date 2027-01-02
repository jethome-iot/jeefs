// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2026 JetHome. All rights reserved.
 *
 * libFuzzer harness for the device identity record API (v1 and v2).
 * An input longer than 256 bytes is a board header followed by a record.
 */

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "jeefs_devid.h"
#include "jeefs_header.h"

#define MAX_IMG 512
#define HEADER_SIZE 256

static void check_signing_bytes(const uint8_t *header, size_t header_len, const uint8_t *record, size_t record_len) {
    uint8_t out[JEEFS_DEVID_SIGNING_SIZE];
    int n = jeefs_devid_signing_bytes(header, header_len, record, record_len, out, sizeof(out));
    if (n == -1)
        return;
    if (n != JEEFS_DEVID_SIGNING_SIZE || memcmp(out, record, 148) != 0 || memcmp(out + 148, header + 108, 70) != 0)
        abort();
}

static void check_set_signature(uint8_t *record, size_t len, int version, int algorithm) {
    static const uint8_t sig[JEEFS_SIG_SECP384R1_SIZE] = {1, 2, 3};
    int size = jeefs_signature_size(algorithm);
    int ok = jeefs_devid_set_signature(record, len, algorithm, sig, size < 0 ? 0 : (size_t) size) == 0;
    int expected = version == 1 ? algorithm <= JEEFS_SIG_SECP256R1
                                : algorithm == JEEFS_SIG_NONE || algorithm == JEEFS_SIG_SECP384R1;
    if (ok != expected)
        abort();
    /* Whatever was stored, the record stays a record of the same version. */
    if (jeefs_devid_detect(record, len) != version || (ok && record[9] != algorithm))
        abort();
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t len) {
    if (len == 0 || len > MAX_IMG)
        return 0;
    uint8_t buf[MAX_IMG];
    memcpy(buf, data, len);

    int ver = jeefs_devid_detect(buf, len);
    (void) jeefs_devid_verify_crc(buf, len);
    if (ver > 0 && jeefs_devid_update_crc(buf, len) == 0 && jeefs_devid_verify_crc(buf, len) != 0)
        abort();

    if (len > HEADER_SIZE)
        check_signing_bytes(buf, HEADER_SIZE, buf + HEADER_SIZE, len - HEADER_SIZE);

    if (ver > 0)
        check_set_signature(buf, len, ver, data[0] ^ data[len - 1]);
    for (int version = 1; version <= 2; version++) {
        if (jeefs_devid_init_version(buf, len, version) != 0)
            break;
        if (jeefs_devid_detect(buf, len) != version || jeefs_devid_verify_crc(buf, len) != 0)
            abort();
        check_set_signature(buf, len, version, data[len / 2]);
    }

    return 0;
}

#ifdef JEEFS_FUZZ_DRIVER
#include <stdio.h>
int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        FILE *f = fopen(argv[i], "rb");
        if (!f)
            continue;
        uint8_t data[MAX_IMG];
        size_t n = fread(data, 1, sizeof(data), f);
        fclose(f);
        LLVMFuzzerTestOneInput(data, n);
        printf("ok: %s (%zu bytes)\n", argv[i], n);
    }
    return 0;
}
#endif
