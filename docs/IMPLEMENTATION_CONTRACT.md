# Implementation contract

What every language implementation of the JEEFS formats must provide, and
how conformance is enforced. New language ports (TypeScript is
planned) gate on this contract from day one. The byte-level ground truth is
[docs/format/](format/); this document defines the *behavioral* surface.

## Scope levels

| Level | Contents | Required in |
|-------|----------|-------------|
| **Core** | header parsing/building — pure functions over byte buffers | every port |
| **Record** | device identity record (`device.id`, v1 and v2) operations | every port |
| **FS** | linked-list file storage (format/list/add/read/write/delete) | C/C++ and Rust; optional for a new port |

## Core operations

Every port provides these over raw byte buffers, with no I/O dependency:

- **detect_version(buf)** — magic `"JETHOME\0"` plus a known version byte
  (1-4). A 12-byte probe suffices; full-header validation is the parser's
  job. An erased or foreign buffer is *"no header"* (`None`/`-1`/`nullopt`)
  — never an exception or crash. Detection MUST NOT depend on
  `signature_version` or the CRC.
- **verify_crc(buf)** — CRC32 (IEEE 802.3, zlib polynomial) over bytes
  `[0, header_size - 4)`, compared against the little-endian stored value.
- **update_crc(buf)** — recalculate and store.
- **init(buf, version)** — zero fill, magic, version byte, CRC. Unknown
  version is an error.
- **is_empty(buf)** — a detected header whose every byte from offset 12
  up to the CRC field is zero is a placeholder (claimed slot, no
  identity yet); populated otherwise; no-header is a distinct third
  outcome. Independent of CRC validity.
- **Field access for current versions (v3, v4)** — string semantics per
  RFC #13: `boardname`/`boardversion` NUL-terminated (at most `size - 1`
  content bytes); the serial slot, `usid` and `cpuid` are bounded strings
  (every byte usable, NUL optional at full length, printable ASCII by
  convention — content validation is the producer's concern). All
  multi-byte fields decode little-endian on any host endianness.
- **signature_version interpretation** — an unknown byte, or an algorithm
  the layout may not carry, is an error **at the interpretation point** (the enum constructor or accessor), never in
  `detect_version` or CRC verification. Full-parse APIs that construct
  typed models (Python `from_bytes`) perform interpretation and therefore
  reject unknown values; byte-view APIs (C struct access, Rust zero-copy,
  C++ views) defer the error to the accessor. Both shapes are conformant.
  The allowed set belongs to the layout (the `SIGNATURES` line of its spec),
  not to the shared enum: P-384 is known to the enum and is an error in a
  header. Storing a signature checks the set and the exact length.

## Record operations

- **detect / verify_crc / update_crc / init** for the 256-byte device
  identity record, gated on the `"JHDEVID\0"` magic. Detection tells the
  caller the record version; creating a record gives version 1 unless the
  caller names version 2. A port never converts one version into the other.
- Strictness is *deliberately harder than headers* (spec-mandated): an
  unknown `record_version`, **or** a `signature_version` the record version
  may not carry, is a detect/parse failure — no forward-compatibility
  guessing. Version 1 carries 0, 1, 2; version 2 carries 0 and 3.
- **set signature** — stores an algorithm with its signature, or the
  algorithm alone with the field zeroed. Anything the layout may not carry is
  refused without touching the record.
- **key_id** (version 2) is stored and returned as it is. No value is an
  error and none has a meaning to the library.
- **signing bytes** (version 2) — the 218-byte message of
  [device-identity-v2.md](format/device-identity-v2.md), built from the stored
  header and record. It is an error when the header is not a complete v3/v4,
  the record is not a v2 stating `SECP384R1`, or the header has no `cpuid`. An
  empty `usid` or `mac` is not an error, and CRCs are not checked here. No
  port hashes, signs or verifies.
- Reserved space (`reserved1`, `reserved2`, `flags` bits): zeroed on
  write, ignored on read — non-zero reserved content is never treated as
  corruption.

## Cross-cutting rules

- **Emptiness, two domains** ([header-common.md](format/header-common.md),
  RFC #14): inside structures empty/reserved is `0x00`; erased medium
  reads `0xFF`; validity is decided by magic/CRC/bounds, never content
  heuristics; the unwritten-slot heuristic accepts both values; an erased
  16-bit link (`0xFFFF`) terminates the file chain like `0`; an
  all-`0x00`/`0xFF` buffer where a header or record is expected means
  *nothing written*, not *corrupt*.
- **Filenames are printable ASCII** (`0x20`-`0x7E`, punctuation included,
  space legal), 1 to 15 content bytes, NUL-terminated
  ([filesystem-v1.md](format/filesystem-v1.md)). The rule binds names the
  caller supplies — create, read, overwrite, delete, locate — and every
  port implementing FS validates the range itself and returns its
  invalid-name error; none may leave the domain to whatever its string
  type happens to allow. Names read back from the medium are reported as
  they are, so enumeration and whole-image parse still handle an image
  older than the rule. The rule exists because that is precisely how the
  ports drifted apart: length-only validation let C accept any byte, Rust
  accept any character UTF-8 can carry, and Python accept anything latin-1
  could encode — and each port's image-building surface added a fourth and
  fifth answer of its own (#116).
- **Wire is little-endian** everywhere; implementations must be correct on
  big-endian hosts (C: `jeefs_endian.h`; Rust: generated `from_le`
  accessors; Python: explicit `<` struct formats).
- **Errors are values.** Library code never panics, aborts or throws
  uncontrolled on any input: C returns negative `EEPROMError` codes; Rust
  returns `Option`/`bool`/`Result`; C++ returns `std::optional`/`bool`;
  Python raises only the documented `ValueError` from constructing-parse
  APIs. Test utilities are held to a softer rule: exit non-zero with a
  message — never crash on malformed input.
- **Wire stability**: header formats v1-v3 are frozen forever; v1/v2 are
  obsolete (parseable, never written anew); v4 is current. New fields
  arrive only via a new version through the RFC process.

## Enforcement — the shared conformance suite

Conformance is not a claim, it is the following tests passing in CI:

| Layer | What it proves |
|-------|----------------|
| NxN cross-language matrix | every generator × every verifier × every committed header vector (v1-v4, minimal + max-length bounded) produce and accept identical bytes |
| Golden images (v3 and v4) | full FS + header images verified by all five languages, byte-stable across commits |
| `generate_vectors.py --check` (CI + prek) | committed vector binaries never drift from their JSON descriptions |
| Committed record vectors | `devid_record_*.bin` parsed by all five languages, `devid_reject_*.bin` refused by all five |
| Signing vectors | `devid_signing_v3/v4`: all five languages build the same 218-byte message; Go also verifies the signature |
| Per-language unit suites | ctest (C/C++), pytest, cargo test, go test — erased buffers, unknown versions, CRC gates, bounded round-trips, byte-level LE locks |
| FS mutation vectors (`fs_vectors/*.ops`) | every port implementing FS applies the same scenario — format, append, `device.id` insert, overwrite, delete, claim, corruption, gates — and must produce the same operation journal and the same image bytes as the C core. A port that also implements the bounded-RAM locator answers the `walk` op: the terminal state, the number of header reads it took, the located file's offset, size and CRC, and whether the streamed payload verified. A port supplies a runner that executes the compiled program described in `tests/cross-language/ops_program.py` — it never parses the scenario text, because one hand-written parser per language is how the existing runners came to disagree (#119) |
| Differential fuzzing (`fuzz_fs_diff`) | the same operation stream is applied to the C core and the Rust port on byte-identical images; libFuzzer steers it toward untaken paths, and any difference in a return value or a single image byte aborts the run. The stream includes the bounded-RAM locator, so the two walkers are compared on the same generated images |
| Verifier rejection suite (`verifiers_reject_mutations`) | the matrix only feeds verifiers valid input, so each one is also required to reject a set of deliberately broken headers and malformed vector metadata — otherwise a check could be dropped and every matrix cell would stay green |

## Conformance status (2026-10)

| Requirement | C | C++ | Python | Rust | Go |
|-------------|---|-----|--------|------| ------ |
| detect_version | `jeefs_header_detect_version` | `HeaderView::detect_version` | `detect_version` | `detect_version` | `DetectVersion` |
| verify/update/init | `jeefs_header_*` | `HeaderBuffer` | model classes | `verify_crc`/`update_crc`/`initialize_header` | `VerifyCRC`/`UpdateCRC`/`InitHeader` |
| is_empty | `jeefs_header_is_empty` | `HeaderView::is_empty` | `header_is_empty` | `header_is_empty` | `HeaderIsEmpty` |
| bounded strings | raw bytes (caller-decoded) | `strnlen` views | `_pack_bounded`/`_unpack_string` | `str_from_bytes` | `String`/`SetString` |
| LE on BE hosts | `jeefs_endian.h` | via C core | `<` struct formats | generated `from_le` accessors | `encoding/binary.LittleEndian` |
| record ops | `jeefs_devid.h` | `DeviceIdView`/`DeviceIdBuffer` | `DeviceIdentityV1`/`V2`, `parse_device_identity` | `devid` module | `NewRecord`/`InitRecordVersion` |
| signing bytes | `jeefs_devid_signing_bytes` | `DeviceIdView::signing_bytes` | `devid_signing_bytes` | `devid_signing_bytes` | `RecordSigningBytes` |
| header build | `init` + struct writes | `HeaderBuffer` + struct access | `EEPROMHeaderV3`/`V4` | `initialize_header` + byte ops | `InitHeader` + checked setters |

Optional per-port extras (not required by the contract): the Python and
Rust ports ship a whole-image tooling surface — `build_image`/`parse_image`
over plain bytes per `filesystem-v1.md` (device.id-first, double CRC,
fs_version stamp/gate, board-header CRC verified on the raw bytes before
anything else, unreadable-payload names reported without aborting the
walk). Each is locked to the C core by the byte-identity of the committed
goldens it must reproduce (`image_build_py_matches_golden[_v4]`,
`image_build_rs_matches_golden[_v4]`); the Rust module is gated on the
`alloc` feature (a subset of `std`), so a `no_std` firmware with an
allocator can rebuild whole images too — the allocation-free header core
is untouched.

Known, accepted deviations:

- Python has no v1/v2 model classes — the versions are obsolete (#16);
  `detect_version` recognizes them, raw bytes remain accessible.
- The C/C++ header *write* path is struct-level (no field-setter API);
  the wrappers expose the packed structs directly.
- Cross-language test utilities hardcode field offsets; they are checked
  by the matrix itself and exempt from the library API rules.

## Adding a language port — checklist

1. Implement the Core and Record operations above.
2. Add a generator and a verifier under `tests/cross-language/`
   (JSON in → bin out; bin + JSON in → field-by-field check).
3. Wire both into the CMake matrix; every committed vector must pass
   N×N against all existing languages.
4. Add golden verifiers for both golden images (v3 and v4).
5. Parse the committed record vectors, refuse the rejection ones, and build
   the message of the signing vectors.
6. Unit-test: erased buffers (both fills), unknown header/record/signature
   versions, CRC corruption, a full-width bounded-string round-trip, and a
   byte-level little-endian decode lock.
7. Add the language's native test runner to CI.

## Go implementation

The native `go/` module implements Core and Record using checked byte views
(`NewHeader`, `NewRecord`). Detection and CRC verification are separate from
header signature interpretation. Methods revalidate caller-owned memory on
every call. `Bytes` returns a CRC-sealed copy; for records it clears reserved
fields and flags. String limits are byte counts; overflow and embedded NUL
are errors. See [the Go package guide](../go/README.md).

Go supplies the fifth generator/verifier in the matrix, both golden image
verifiers, the record-vector verifier and the verifier rejection suite.
No behavioral contract corrections were required to implement the port.
