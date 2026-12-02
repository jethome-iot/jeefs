# meter.cal vectors

Vectors for the JSON file `meter.cal`
([docs/format/meter-calibration-v1.md](../../docs/format/meter-calibration-v1.md)).

- `files/` — file contents: `full.json` (every key), `minimal.json`
  (required keys only, no calibrated group) and one broken or foreign file
  per outcome.
- `cases.json` — one case per read outcome: which file, which board header,
  which corruption, and the expected outcome (`ok`, `no_record`,
  `corrupt`, `unsupported`, `foreign`) for a reader built for
  `reader_board_model`.
- `images/<case>.bin` — the 8192-byte EEPROM image of each case: board
  header v4 (v3 where the case says so) and a JEEFS chain holding
  `meter.cal`; the free space is zero.
- `generate_images.py` — rebuilds the images; `--check` verifies the
  committed ones.
- `reference_reader.py` — the read procedure step by step; the Python test
  (`python/tests/test_metercal.py`) checks every image against its expected
  outcome with it.
