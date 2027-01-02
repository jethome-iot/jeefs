// SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
/*
 * Copyright (c) 2026 JetHome. All rights reserved.
 *
 * Tests for the header-only C++ FS wrapper (jeefs::FileSystem).
 *
 * FS behavior itself is covered by the C suite (test_05); this test focuses
 * on the wrapper: RAII, buffers, error propagation, header round-trips.
 */

/* Tests must assert in every build type, including -DNDEBUG ones. */
#undef NDEBUG
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include "jeefspp.hpp"
// Guard-collision regression: the old wrapper reused JEEFS_JEEFS_H, wiping
// whichever header came second. All three must coexist in one TU.
#include "jeefs.h"
#include "jeefs_headerpp.hpp"

static const char *kPath = TEST_DIR "/test_04_eeprom.bin";
static const uint16_t kSize = 8192;

static void make_blank_image(const char *path = kPath, uint16_t size = kSize) {
    FILE *f = fopen(path, "wb");
    assert(f != nullptr);
    std::vector<uint8_t> zeros(size, 0);
    size_t written = fwrite(zeros.data(), 1, zeros.size(), f);
    assert(written == zeros.size());
    fclose(f);
}

static void test_device_id_record() {
    // DeviceIdBuffer/DeviceIdView over the C record API (issue #60):
    // init -> fill -> re-CRC -> parse round-trip, stored as a JEEFS file.
    jeefs::DeviceIdBuffer rec;
    assert(rec.valid());
    auto &r = rec.record();
    memcpy(r.device_model, "JetHub-D2", 9);
    memcpy(r.device_serial, "DSN-0001", 8);
    memcpy(r.hw_revision, "1.2a", 4);
    assert(rec.update_crc());

    jeefs::DeviceIdView v = rec.view();
    assert(v.detect().value_or(-1) == 1);
    assert(v.verify_crc());
    assert(v.device_model() == "JetHub-D2");
    assert(v.device_serial() == "DSN-0001");
    assert(v.hw_revision() == "1.2a");

    // The record travels as the reserved JEEFS file name
    static_assert(sizeof(JEEFS_DEVICE_ID_FILENAME) - 1 <= JEEFS_FILE_NAME_LENGTH,
                  "reserved name must fit the file name limit");

    // Committed cross-language vector (expectations mirror its .json)
    FILE *f = fopen(VECTORS_DIR "/devid_record_v1.bin", "rb");
    assert(f != nullptr);
    std::vector<uint8_t> raw(256);
    assert(fread(raw.data(), 1, raw.size(), f) == raw.size());
    fclose(f);
    jeefs::DeviceIdView cv(raw);
    assert(cv.detect().value_or(-1) == 1);
    assert(cv.verify_crc());
    assert(cv.device_model() == "JetHub-D2");
    assert(cv.device_serial() == "DSN-2026-000042");
    assert(cv.hw_revision() == "1.2a");
}

static std::vector<uint8_t> read_vector(const char *path, size_t size) {
    FILE *f = fopen(path, "rb");
    assert(f != nullptr);
    std::vector<uint8_t> raw(size);
    assert(fread(raw.data(), 1, raw.size(), f) == raw.size());
    fclose(f);
    return raw;
}

static void test_device_id_vectors() {
    const auto unsigned_raw = read_vector(VECTORS_DIR "/devid_record_v2.bin", 256);
    const jeefs::DeviceIdView unsigned_record(unsigned_raw);
    assert(unsigned_record.detect().value_or(-1) == 2);
    assert(unsigned_record.verify_crc());
    assert(unsigned_record.key_id().value_or(0xFF) == 0);
    assert(unsigned_record.record_v2().signature_version == JEEFS_SIG_NONE);

    const auto signed_raw = read_vector(VECTORS_DIR "/devid_record_v2_secp384r1.bin", 256);
    const jeefs::DeviceIdView signed_record(signed_raw);
    assert(signed_record.detect().value_or(-1) == 2);
    assert(signed_record.verify_crc());
    assert(signed_record.key_id().value_or(0) == 1);
    assert(signed_record.record_v2().signature_version == JEEFS_SIG_SECP384R1);
    assert(signed_record.device_model() == "JetHub-D2");
    assert(signed_record.device_serial() == "DSN-2026-000440");
    assert(signed_record.hw_revision() == "1.2a");

    for (const char *path: {VECTORS_DIR "/devid_signing_v3.bin", VECTORS_DIR "/devid_signing_v4.bin"}) {
        const auto raw = read_vector(path, 256 + 256 + JEEFS_DEVID_SIGNING_SIZE);
        const auto message =
                jeefs::DeviceIdView(raw.data() + 256, 256).signing_bytes(jeefs::HeaderView(raw.data(), 256));
        assert(message.has_value());
        assert(memcmp(message->data(), raw.data() + 512, message->size()) == 0);
    }
    for (const char *path: {VECTORS_DIR "/devid_reject_v1_secp384r1.bin", VECTORS_DIR "/devid_reject_v2_secp256r1.bin",
                            VECTORS_DIR "/devid_reject_version3.bin"})
        assert(!jeefs::DeviceIdView(read_vector(path, 256)).detect().has_value());
    const auto damaged = read_vector(VECTORS_DIR "/devid_reject_v2_crc.bin", 256);
    assert(jeefs::DeviceIdView(damaged).detect().value_or(-1) == 2);
    assert(!jeefs::DeviceIdView(damaged).verify_crc());
}

static void test_device_id_record_v2() {
    // header, record and the message the signature covers, back to back
    const auto raw = read_vector(VECTORS_DIR "/devid_signing_v4.bin", 256 + 256 + JEEFS_DEVID_SIGNING_SIZE);
    const jeefs::HeaderView header(raw.data(), 256);
    const jeefs::DeviceIdView stored(raw.data() + 256, 256);
    assert(stored.detect().value_or(-1) == 2);
    assert(stored.verify_crc());
    assert(stored.key_id().value_or(0) == 1);
    assert(stored.device_serial() == "DSN-2026-000440");
    const auto message = stored.signing_bytes(header);
    assert(message.has_value());
    assert(memcmp(message->data(), raw.data() + 512, message->size()) == 0);

    // The same record written field by field
    jeefs::DeviceIdBuffer rec(2);
    rec.record_v2().key_id = 1;
    strncpy(rec.record_v2().device_model, "JetHub-D2", sizeof(rec.record_v2().device_model));
    strncpy(rec.record_v2().device_serial, "DSN-2026-000440", sizeof(rec.record_v2().device_serial));
    strncpy(rec.record_v2().hw_revision, "1.2a", sizeof(rec.record_v2().hw_revision));
    assert(!rec.view().signing_bytes(header).has_value()); // the algorithm is not stated yet
    assert(rec.set_signature(JEEFS_SIG_SECP384R1, nullptr, 0));
    assert(rec.view().signing_bytes(header) == message);
    assert(!rec.set_signature(JEEFS_SIG_SECP256R1, stored.record_v2().signature, 64));
    assert(rec.set_signature(JEEFS_SIG_SECP384R1, stored.record_v2().signature, 96));
    rec.record_v2().timestamp = stored.record_v2().timestamp;
    assert(rec.update_crc());
    assert(memcmp(rec.data(), stored.data(), 256) == 0);

    // v1 has no key_id, an unknown version gives an empty buffer
    assert(!jeefs::DeviceIdBuffer().view().key_id().has_value());
    assert(jeefs::DeviceIdBuffer(3).size() == 0);

    // The header has no room for a P-384 signature
    jeefs::HeaderBuffer board(4);
    assert(!board.set_signature(JEEFS_SIG_SECP384R1, stored.record_v2().signature, 96));
    board.data()[9] = JEEFS_SIG_SECP384R1;
    assert(!board.view().signature_algorithm().has_value());
}

int main() {
    make_blank_image();
    test_device_id_record();
    test_device_id_record_v2();
    test_device_id_vectors();

    // C symbols visible in the same TU (fails to compile on guard collision).
    static_assert(JEEFS_FILE_NAME_LENGTH == 15, "C macro must be visible");

    jeefs::FileSystem fs(kPath, kSize);
    assert(fs.valid());

    assert(fs.format(3) == 0);

    // Header round-trip through the pure header wrapper: composition of the
    // two C++ layers, no parsing duplicated inside FileSystem.
    auto hdr = fs.readHeader();
    assert(hdr.has_value());
    // exactly the header, not the header region: v3 header is 256 bytes
    assert(hdr->size() == 256);
    jeefs::HeaderView view(*hdr);
    assert(view.detect_version().value_or(-1) == 3);
    assert(view.verify_crc());

    // add + read back
    const std::vector<uint8_t> data = {1, 2, 3, 4, 5, 6, 7, 8};
    assert(fs.addFile("config", data) > 0);

    auto rd = fs.readFile("config");
    assert(rd.has_value());
    assert(*rd == data);

    // list contains exactly the one file
    auto names = fs.listFiles();
    assert(names.has_value());
    assert(names->size() == 1);
    assert(names->at(0) == "config");

    // duplicate add is refused
    assert(fs.addFile("config", data) <= 0);

    // name longer than JEEFS_FILE_NAME_LENGTH is refused
    assert(fs.addFile("abcdefghijklmnop", data) < 0);

    // same-size overwrite
    const std::vector<uint8_t> data2 = {9, 9, 9, 9, 9, 9, 9, 9};
    assert(fs.writeFile("config", data2) > 0);
    rd = fs.readFile("config");
    assert(rd.has_value());
    assert(*rd == data2);

    // missing file: no value, error code retained
    auto missing = fs.readFile("nope");
    assert(!missing.has_value());
    assert(fs.lastError() <= 0);

    // payload larger than the C API's uint16_t size must be rejected, not
    // silently truncated by the size cast (65544 would wrap to 8 bytes)
    const std::vector<uint8_t> huge(65544, 0xAA);
    assert(fs.addFile("huge", huge) < 0);
    assert(fs.writeFile("config", huge) < 0);
    rd = fs.readFile("config");
    assert(rd.has_value());
    assert(*rd == data2);

    // consistency check on a healthy image
    assert(fs.checkConsistency() == 1);

    // header write round-trip through the wrapper
    assert(fs.setHeader(hdr->data()) == 0);
    assert(fs.checkConsistency() == 1);

    // deletion via the wrapper
    assert(fs.deleteFile("nope") < 0);

    // move semantics: source becomes invalid, target keeps working
    jeefs::FileSystem fs2 = std::move(fs);
    assert(fs2.valid());
    assert(!fs.valid());
    auto rd2 = fs2.readFile("config");
    assert(rd2.has_value());
    assert(*rd2 == data2);

    // invalid descriptor: optional-returning methods must fail cleanly, not
    // size buffers from an uninitialized descriptor
    jeefs::FileSystem bad("/nonexistent-dir/eeprom.bin", kSize);
    assert(!bad.valid());
    assert(!bad.readFile("config").has_value());
    assert(!bad.listFiles().has_value());
    assert(!bad.readHeader().has_value());
    assert(bad.format(3) < 0);
    assert(bad.addFile("x", data) < 0);
    assert(bad.writeFile("x", data) < 0);
    assert(bad.deleteFile("x") < 0);
    assert(bad.checkConsistency() < 0);
    std::vector<uint8_t> hdrbuf(256, 0);
    assert(bad.setHeader(hdrbuf.data()) < 0);
    assert(bad.lastError() < 0);

    // payloads the int16_t C return cannot represent (> INT16_MAX) must be
    // rejected even when they fit the EEPROM: on a 64K image AddFile would
    // write 40000 bytes and report 40000 % 32768 = 7232 (issue #9)
    static const char *kBigPath = TEST_DIR "/test_04_eeprom_big.bin";
    make_blank_image(kBigPath, 65535);
    jeefs::FileSystem fsBig(kBigPath, 65535);
    assert(fsBig.valid());
    assert(fsBig.format(3) == 0);
    const std::vector<uint8_t> wide(40000, 1);
    assert(fsBig.addFile("big", wide) < 0);

    // v1 header (512 B): readHeader must return the full v1 size and a
    // successful probe sequence must not leave a stale lastError from the
    // failed 256-byte attempt
    make_blank_image();
    jeefs::FileSystem fs3(kPath, kSize);
    assert(fs3.valid());
    assert(fs3.format(1) == 0);
    auto hdr1 = fs3.readHeader();
    assert(hdr1.has_value());
    assert(hdr1->size() == 512);
    assert(fs3.lastError() == 0);

    printf("test_04: OK\n");
    return 0;
}
