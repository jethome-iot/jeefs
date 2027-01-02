// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2026 JetHome. All rights reserved.
 *
 * Device identity record API tests (v1 and v2): init/detect/CRC
 * round-trip, strict version gates, erased-buffer semantics, reserved
 * bytes ignored on read, the P-384 signature and the message it covers.
 */

/* Tests must assert in every build type, including -DNDEBUG ones. */
#undef NDEBUG
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "jeefs_devid.h"
#include "jeefs_header.h"

static void test_init_detect_verify(void) {
    uint8_t rec[256];
    assert(jeefs_devid_init(rec, sizeof(rec)) == 0);
    assert(memcmp(rec, "JHDEVID\0", 8) == 0);
    assert(rec[8] == 1);
    assert(jeefs_devid_detect(rec, sizeof(rec)) == 1);
    assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == 0);
    printf("  init/detect/verify: OK\n");
}

static void test_erased_buffers_are_no_record(void) {
    uint8_t rec[256];
    memset(rec, 0x00, sizeof(rec));
    assert(jeefs_devid_detect(rec, sizeof(rec)) == -1);
    memset(rec, 0xFF, sizeof(rec));
    assert(jeefs_devid_detect(rec, sizeof(rec)) == -1);
    printf("  erased buffers = no record: OK\n");
}

static void test_unknown_versions_rejected(void) {
    uint8_t rec[256];
    assert(jeefs_devid_init(rec, sizeof(rec)) == 0);

    rec[8] = 3; /* unknown record_version */
    assert(jeefs_devid_detect(rec, sizeof(rec)) == -1);
    rec[8] = 0;
    assert(jeefs_devid_detect(rec, sizeof(rec)) == -1);
    rec[8] = 1;

    /* Each record version has its own algorithms. */
    static const int allowed[3][5] = {{0}, {1, 1, 1, 0, 0}, {1, 0, 0, 1, 0}};
    for (int version = 1; version <= 2; version++) {
        for (int algorithm = 0; algorithm < 5; algorithm++) {
            rec[8] = (uint8_t) version;
            rec[9] = (uint8_t) algorithm;
            assert(jeefs_devid_detect(rec, sizeof(rec)) == (allowed[version][algorithm] ? version : -1));
        }
    }
    printf("  unknown versions rejected: OK\n");
}

static void test_crc_gates_content(void) {
    uint8_t rec[256];
    assert(jeefs_devid_init(rec, sizeof(rec)) == 0);
    rec[12] = 'X'; /* device_model corrupted after CRC */
    assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == -1);
    assert(jeefs_devid_update_crc(rec, sizeof(rec)) == 0);
    assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == 0);
    printf("  CRC gates content: OK\n");
}

static void test_nonzero_reserved_is_not_corruption(void) {
    /* Readers MUST ignore reserved content (spec): a record whose reserved
     * bytes are non-zero but whose CRC is valid parses fine. */
    uint8_t rec[256];
    assert(jeefs_devid_init(rec, sizeof(rec)) == 0);
    rec[94] = 0xAA; /* inside reserved2 */
    rec[92] = 0x01; /* a reserved flags bit */
    assert(jeefs_devid_update_crc(rec, sizeof(rec)) == 0);
    assert(jeefs_devid_detect(rec, sizeof(rec)) == 1);
    assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == 0);
    printf("  non-zero reserved ignored: OK\n");
}

static void test_short_buffer(void) {
    uint8_t rec[256];
    assert(jeefs_devid_init(rec, 255) == -1);
    assert(jeefs_devid_init(rec, sizeof(rec)) == 0);
    assert(jeefs_devid_detect(rec, 255) == -1);
    assert(jeefs_devid_verify_crc(rec, 100) == -1);
    printf("  short buffer rejected: OK\n");
}

static void read_vector(const char *path, uint8_t *buf, size_t size) {
    FILE *f = fopen(path, "rb");
    assert(f != NULL);
    assert(fread(buf, 1, size, f) == size);
    fclose(f);
}

static void test_init_version(void) {
    uint8_t rec[257];
    memset(rec, 0xA5, sizeof(rec));
    assert(jeefs_devid_init_version(rec, 256, 2) == 0);
    assert(jeefs_devid_detect(rec, 256) == 2);
    assert(jeefs_devid_verify_crc(rec, 256) == 0);
    for (size_t i = 9; i < 252; i++)
        assert(rec[i] == 0);
    assert(rec[256] == 0xA5);

    uint8_t before[256];
    memcpy(before, rec, sizeof(before));
    assert(jeefs_devid_init_version(rec, 256, 0) == -1);
    assert(jeefs_devid_init_version(rec, 256, 3) == -1);
    assert(jeefs_devid_init_version(rec, 255, 2) == -1);
    assert(memcmp(rec, before, sizeof(before)) == 0);
    printf("  init of a chosen version: OK\n");
}

static void test_set_signature(void) {
    uint8_t rec[256], before[256], sig[96];
    for (size_t i = 0; i < sizeof(sig); i++)
        sig[i] = (uint8_t) (i + 1);

    assert(jeefs_devid_init_version(rec, sizeof(rec), 2) == 0);
    rec[10] = 7; /* key_id */
    rec[244] = 9; /* timestamp */
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP384R1, sig, 96) == 0);
    assert(rec[9] == 3 && rec[10] == 7 && rec[147] == 0 && rec[244] == 9);
    assert(memcmp(rec + 148, sig, 96) == 0);

    /* Refused without a change: an algorithm of the other layout, a wrong size. */
    memcpy(before, rec, sizeof(before));
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP256R1, sig, 64) == -1);
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP384R1, sig, 95) == -1);
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP384R1, NULL, 96) == -1);
    assert(jeefs_devid_set_signature(rec, sizeof(rec), 259, sig, 96) == -1); /* 3 in the low byte */
    assert(jeefs_devid_set_signature(rec, sizeof(rec), -1, NULL, 0) == -1);
    assert(memcmp(rec, before, sizeof(before)) == 0);

    /* No signature yet: the algorithm is stated, the field is zeroed. */
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP384R1, NULL, 0) == 0);
    assert(rec[9] == 3);
    for (size_t i = 148; i < 244; i++)
        assert(rec[i] == 0);

    /* v1 keeps its own field; P-384 does not fit there. */
    assert(jeefs_devid_init(rec, sizeof(rec)) == 0);
    memcpy(before, rec, sizeof(before));
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP384R1, sig, 96) == -1);
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP384R1, NULL, 0) == -1);
    assert(memcmp(rec, before, sizeof(before)) == 0);
    memset(rec + 180, 0xEE, 64);
    assert(jeefs_devid_set_signature(rec, sizeof(rec), JEEFS_SIG_SECP192R1, sig, 48) == 0);
    assert(rec[9] == 1 && rec[179] == 0 && memcmp(rec + 180, sig, 48) == 0);
    for (size_t i = 228; i < 244; i++)
        assert(rec[i] == 0);
    printf("  set signature: OK\n");
}

static void test_header_refuses_p384(void) {
    uint8_t header[256], before[256], sig[96];
    memset(sig, 0x11, sizeof(sig));
    for (int version = 3; version <= 4; version++) {
        assert(jeefs_header_init(header, sizeof(header), version) == 0);
        memcpy(before, header, sizeof(before));
        assert(jeefs_header_set_signature(header, sizeof(header), JEEFS_SIG_SECP384R1, sig, 96) == -1);
        assert(memcmp(header, before, sizeof(before)) == 0);
        header[9] = JEEFS_SIG_SECP384R1;
        assert(jeefs_header_signature_algorithm(header, sizeof(header)) == -1);

        header[9] = 0;
        assert(jeefs_header_set_signature(header, sizeof(header), JEEFS_SIG_SECP256R1, sig, 64) == 0);
        assert(jeefs_header_signature_algorithm(header, sizeof(header)) == JEEFS_SIG_SECP256R1);
        assert(memcmp(header + 180, sig, 64) == 0 && header[244] == 0);
    }
    printf("  header refuses P-384: OK\n");
}

static void test_signing_bytes_vectors(void) {
    /* header, record and the message, back to back */
    static const char *const paths[] = {VECTORS_DIR "/devid_signing_v3.bin", VECTORS_DIR "/devid_signing_v4.bin"};
    for (int i = 0; i < 2; i++) {
        uint8_t v[256 + 256 + JEEFS_DEVID_SIGNING_SIZE], out[JEEFS_DEVID_SIGNING_SIZE + 1];
        read_vector(paths[i], v, sizeof(v));
        uint8_t *header = v, *record = v + 256;
        assert(jeefs_header_detect_version(header, 256) == 3 + i);
        assert(jeefs_header_verify_crc(header, 256) == 0);
        assert(jeefs_devid_detect(record, 256) == 2 && jeefs_devid_verify_crc(record, 256) == 0);
        assert(record[10] == 1); /* key_id */

        out[JEEFS_DEVID_SIGNING_SIZE] = 0xA5;
        assert(jeefs_devid_signing_bytes(header, 256, record, 256, out, JEEFS_DEVID_SIGNING_SIZE) == 218);
        assert(memcmp(out, v + 512, JEEFS_DEVID_SIGNING_SIZE) == 0);
        assert(out[JEEFS_DEVID_SIGNING_SIZE] == 0xA5);

        /* Neither the signature nor the timestamp nor the CRCs are covered. */
        memset(record + 148, 0, 108);
        header[252] ^= 1;
        assert(jeefs_devid_signing_bytes(header, 256, record, 256, out, sizeof(out)) == 218);
        assert(memcmp(out, v + 512, JEEFS_DEVID_SIGNING_SIZE) == 0);
    }
    printf("  signing bytes, committed vectors: OK\n");
}

static void test_signing_bytes_refusals(void) {
    uint8_t v[512], out[JEEFS_DEVID_SIGNING_SIZE], untouched[JEEFS_DEVID_SIGNING_SIZE];
    uint8_t *header = v, *record = v + 256;
    read_vector(VECTORS_DIR "/devid_signing_v4.bin", v, sizeof(v));
    memset(out, 0xA5, sizeof(out));
    memset(untouched, 0xA5, sizeof(untouched));
#define REFUSED(header_len, record_len, out_len)                                                                       \
    assert(jeefs_devid_signing_bytes(header, header_len, record, record_len, out, out_len) == -1 &&                    \
           memcmp(out, untouched, sizeof(out)) == 0)

    REFUSED(255, 256, sizeof(out));
    REFUSED(256, 255, sizeof(out));
    REFUSED(256, 256, sizeof(out) - 1);
    assert(jeefs_devid_signing_bytes(NULL, 256, record, 256, out, sizeof(out)) == -1);
    assert(jeefs_devid_signing_bytes(header, 256, NULL, 256, out, sizeof(out)) == -1);
    assert(jeefs_devid_signing_bytes(header, 256, record, 256, NULL, sizeof(out)) == -1);

    header[8] = 2; /* no such fields to rely on before v3 */
    REFUSED(256, 256, sizeof(out));
    header[8] = 4;
    record[9] = 0; /* not a signed record */
    REFUSED(256, 256, sizeof(out));
    record[8] = 1; /* not v2 */
    REFUSED(256, 256, sizeof(out));
    record[8] = 2;
    record[9] = 3;

    uint8_t cpuid0 = header[140];
    header[140] = 0x00;
    REFUSED(256, 256, sizeof(out));
    header[140] = 0xFF;
    REFUSED(256, 256, sizeof(out));
    header[140] = cpuid0;
#undef REFUSED

    /* An absent usid and mac are the caller's decision. */
    memset(header + 108, 0, 32);
    memset(header + 172, 0xFF, 6);
    assert(jeefs_devid_signing_bytes(header, 256, record, 256, out, sizeof(out)) == 218);
    assert(out[148] == 0 && out[180] == cpuid0 && out[212] == 0xFF && out[217] == 0xFF);
    printf("  signing bytes refusals: OK\n");
}

static void test_rejection_vectors(void) {
    uint8_t rec[256];
    static const char *const no_record[] = {VECTORS_DIR "/devid_reject_v1_secp384r1.bin",
                                            VECTORS_DIR "/devid_reject_v2_secp256r1.bin",
                                            VECTORS_DIR "/devid_reject_version3.bin"};
    for (size_t i = 0; i < sizeof(no_record) / sizeof(no_record[0]); i++) {
        read_vector(no_record[i], rec, sizeof(rec));
        assert(jeefs_devid_detect(rec, sizeof(rec)) == -1);
        assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == -1);
    }
    read_vector(VECTORS_DIR "/devid_reject_v2_crc.bin", rec, sizeof(rec));
    assert(jeefs_devid_detect(rec, sizeof(rec)) == 2);
    assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == -1);
    printf("  rejection vectors: OK\n");
}

static void test_committed_vector_v2(void) {
    DeviceIdentityV2 rec;
    read_vector(VECTORS_DIR "/devid_record_v2.bin", (uint8_t *) &rec, sizeof(rec));
    assert(jeefs_devid_detect((const uint8_t *) &rec, sizeof(rec)) == 2);
    assert(jeefs_devid_verify_crc((const uint8_t *) &rec, sizeof(rec)) == 0);
    assert(rec.signature_version == JEEFS_SIG_NONE && rec.key_id == 0);

    read_vector(VECTORS_DIR "/devid_record_v2_secp384r1.bin", (uint8_t *) &rec, sizeof(rec));
    assert(jeefs_devid_detect((const uint8_t *) &rec, sizeof(rec)) == 2);
    assert(jeefs_devid_verify_crc((const uint8_t *) &rec, sizeof(rec)) == 0);
    assert(rec.signature_version == JEEFS_SIG_SECP384R1 && rec.key_id == 1);
    assert(strncmp(rec.device_model, "JetHub-D2", sizeof(rec.device_model)) == 0);
    assert(strncmp(rec.device_serial, "DSN-2026-000440", sizeof(rec.device_serial)) == 0);
    assert(strncmp(rec.hw_revision, "1.2a", sizeof(rec.hw_revision)) == 0);
    assert(rec.signature[0] == 0xCE && rec.signature[95] == 0xB4);
    printf("  committed v2 vectors: OK\n");
}

static void test_committed_vector(void) {
    /* Cross-language lock: parse the committed record vector; expectations
     * mirror test-vectors/vectors/devid_record_v1.json. */
    FILE *f = fopen(VECTORS_DIR "/devid_record_v1.bin", "rb");
    assert(f != NULL);
    uint8_t rec[256];
    assert(fread(rec, 1, sizeof(rec), f) == sizeof(rec));
    fclose(f);

    assert(jeefs_devid_detect(rec, sizeof(rec)) == 1);
    assert(jeefs_devid_verify_crc(rec, sizeof(rec)) == 0);
    assert(memcmp(rec + 12, "JetHub-D2", 10) == 0);
    assert(memcmp(rec + 44, "DSN-2026-000042", 16) == 0);
    assert(memcmp(rec + 76, "1.2a", 5) == 0);
    printf("  committed vector: OK\n");
}

int main(void) {
    printf("test_07: device identity record API\n");
    test_committed_vector();
    test_init_detect_verify();
    test_erased_buffers_are_no_record();
    test_unknown_versions_rejected();
    test_crc_gates_content();
    test_nonzero_reserved_is_not_corruption();
    test_short_buffer();
    test_init_version();
    test_set_signature();
    test_header_refuses_p384();
    test_committed_vector_v2();
    test_rejection_vectors();
    test_signing_bytes_vectors();
    test_signing_bytes_refusals();
    printf("test_07: all OK\n");
    return 0;
}
