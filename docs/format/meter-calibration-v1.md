# Meter calibration file `meter.cal`, format version 1

## What it is

The factory calibration of an energy meter's measuring board: the
coefficients that make the board's metering chip read correctly, measured
on that board by the calibration station. It is a **JSON file** named
`meter.cal`, stored in the JEEFS filesystem ([filesystem-v1.md](filesystem-v1.md))
of the EEPROM on the board it describes. This page is the canonical
description, with the write and read procedures; the JSON Schema
[meter-calibration-v1.schema.json](meter-calibration-v1.schema.json)
(draft 2020-12) states the same key rules for validators, and where the two
disagree the schema is wrong.

The file describes **the board and its chip only**. Current transformers
(CT) are not part of the board: each channel may carry a CT of any ratio,
with its own spread, chosen in the field. The calibration is therefore taken
with the station driving the board's current inputs directly with secondary
current — through the board's own burden resistors, no CT in the loop — and
every current coefficient is stated against that secondary current
(`i_scale_ratio` below). The CT of each channel, its ratio and phase error,
is configured in the firmware and applied on top of this file.

Format version 1 defines one chip, the **ATM90E32AS** (three channels).
Its references are the ATM90E32AS datasheet, Atmel-46003, and the
application note, Atmel-46103. Another chip is added to this page as a new
`chip` value with a body object named after it, without a new format
version; a reader that does not know a file's chip reports the file as
**unsupported**.

## Encoding

- JSON text per RFC 8259, UTF-8 without a byte-order mark; the root is an
  object. Keys are unique within each object. `NaN` and `Infinity` are not
  JSON.
- At most **2048 bytes**. Writers emit compact JSON — no whitespace between
  tokens; readers accept any valid JSON within the size limit.
- An integer is a number written without a fraction or exponent: `1.0` or
  `1e3` where the format wants an integer is a wrong type. (JSON Schema's
  `integer` alone would accept them; this rule is part of the format.)
- Integrity is the JEEFS file CRC32 that covers the file data; the JSON
  carries no checksum of its own.
- Version 1 files are unsigned. A signature, if ever introduced, goes into a
  separate file.

## Format version

`format_version` is a required integer in the root object; this document
defines version **1**. Every format version keeps the encoding above — at
most 2048 bytes of UTF-8 JSON with an object root — and the
`format_version` key, so a reader can find the version of any file.

- Any change to the common root keys (all but the chip body) or to the
  keys of an existing chip body — a key added, removed or renamed, a type,
  range, unit or meaning changed, an optional key made required — makes a
  new format version, with its own document and schema. Adding a chip — a
  new `chip` value and the body key named after it — does not.
- A reader that does not know a file's `format_version` reports the file as
  **unsupported** and interprets nothing else in it.
- Within a known version and chip, a key they do not define makes the file
  **corrupt**: every change to that key set raises the version, so an
  unknown key can only be a writer's error — a misspelt optional key would
  otherwise read as an uncalibrated group.

## Root object

All keys are required. The root carries exactly one chip body: the key
named by `chip`.

| Key                 | JSON type | Meaning |
|---------------------|-----------|---------|
| `format_version`    | integer   | `1` |
| `chip`              | string    | Metering chip: `"atm90e32as"` |
| `board_model`       | string    | Measuring board model, e.g. `"JXD-D3-PM3-3"` |
| `board_revision`    | string    | Measuring board revision, e.g. `"1.2"` |
| `board_serial`      | string    | Measuring board serial number, 1-32 characters |
| `ref_voltage_mv`    | integer   | Calibration point voltage, mV, 1..4294967295 |
| `ref_current_ua`    | integer   | Calibration point secondary current, µA, 1..4294967295 |
| `i_scale_ratio`     | integer   | Current scale of the gains, 1..65535 (see below) |
| `line_freq_hz`      | integer   | Line frequency of the calibration: `50` or `60` |
| `line_verified`     | boolean   | The check on the line passed after calibration |
| `ambient_temp_c`    | number    | Ambient temperature, °C |
| `station_id`        | string    | Calibration station identifier |
| `ref_instrument_id` | string    | Reference meter serial number; may be empty |
| `timestamp_unix_s`  | integer   | Calibration time, Unix seconds, UTC, 0..9223372036854775807 |
| `operator_code`     | integer   | Station operator code, 0..4294967295 |
| `atm90e32as`        | object    | The chip body when `chip` is `"atm90e32as"` (below) |

- The integer ranges fit unsigned 32-bit values, `i_scale_ratio` unsigned
  16-bit and `timestamp_unix_s` signed 64-bit, so a reader can hold every
  valid value in a fixed-width integer.
- All strings are printable ASCII (0x20-0x7E). `board_model`,
  `board_revision`, `board_serial` and `station_id` are not empty.
- `board_serial` equals the `board_serial` of the header v4
  ([header-v4.md](header-v4.md)) of the EEPROM that carries the file —
  which is why it is at most 32 characters. It binds the file to its board.
  `board_model` and `board_revision` name the board the station calibrated,
  normally the same text as the header's `boardname` and `boardversion`;
  they are not compared with the header.
- `ref_voltage_mv`, `ref_current_ua`: the calibration point the station
  applied — voltage on the board's voltage inputs, and **secondary**
  current injected into the board's current inputs through the board's own
  burden resistors.
- `line_verified` false means the station did not finish the line check;
  the coefficients are still the measured ones.
- `ambient_temp_c`, `station_id`, `ref_instrument_id`, `timestamp_unix_s`,
  `operator_code` record the circumstances of the calibration; readers do
  not derive coefficients from them.

### Current scale (`i_scale_ratio`)

The current gains are calibrated so that the chip reports
**secondary current × `i_scale_ratio`**: on the ATM90E32AS, one LSB of
`IrmsX` (1 mA, 46003 §5.6.2) stands for 1/`i_scale_ratio` mA of secondary
current at the board input, at the file's `pga_gain`. The value is a scale
of the board, not a CT property: a station that calibrates at
`i_scale_ratio` 2000 makes the chip read a 2000:1 CT's primary current
directly, but the file stays valid for any CT. For phase `p` with an N:1 CT
and PGA gain `g` on its input, the linear gain definition of the chip
(46103 §4.2.6: gain = reference / measured × 32768) gives

```text
Igain_channel = igain[p] × N / i_scale_ratio × pga_gain[p] / g
```

The result must fit the 16-bit register; the firmware decides what to do
when it does not.

## ATM90E32AS body (`atm90e32as`)

Every array holds exactly three elements, indexed by phase: `[0]` A,
`[1]` B, `[2]` C. Register addresses and encodings are those of the
ATM90E32AS datasheet (46003 §5.4).

| Key             | Value                          | Register               | Group         |
|-----------------|--------------------------------|------------------------|---------------|
| `pga_gain`      | 3 × integer 1, 2 or 4          | MMode1 (34H)           | required      |
| `ugain`         | 3 × integer 1..65535           | UgainA-C 61H/65H/69H   | gains         |
| `igain`         | 3 × integer 1..65535           | IgainA-C 62H/66H/6AH   | gains         |
| `uoffset`       | 3 × integer −32768..32767      | UoffsetA-C 63H/67H/6BH | rms offsets   |
| `ioffset`       | 3 × integer −32768..32767      | IoffsetA-C 64H/68H/6CH | rms offsets   |
| `poffset`       | 3 × integer −32768..32767      | PoffsetA-C 41H/43H/45H | power offsets |
| `qoffset`       | 3 × integer −32768..32767      | QoffsetA-C 42H/44H/46H | power offsets |
| `pqgain`        | 3 × integer −32768..32767      | PQGainA-C 47H/49H/4BH  | energy gain   |
| `phi_cycles`    | 3 × integer −255..255          | PhiA-C 48H/4AH/4CH     | phase         |
| `plconst`       | integer 1..4294967295          | PLconstH:L 31H:32H     | optional      |
| `err_pf1_pct`   | 3 × number                     | —                      | optional      |
| `err_pf05l_pct` | 3 × number                     | —                      | optional      |
| `err_worst_pct` | 3 × number                     | —                      | optional      |

**Groups.** A group is calibrated when its keys are present: gains —
`ugain` and `igain`; rms offsets — `uoffset` and `ioffset`; power offsets —
`poffset` and `qoffset`; energy gain — `pqgain`; phase — `phi_cycles`. A
group that is absent was not calibrated: the chip keeps its power-on values
(gains 32768, everything else 0). A group with one of its two keys only is
corrupt.

- `pga_gain`: the PGA gain of each **current input I1, I2, I3** (I0-I2 in
  ChannelMapI codes) during calibration, `1`, `2` or `4` (MMode1 codes
  `00`, `01`, `10`, 46003 §5.4.1). The calibration is taken with ChannelMapI
  (01H) and ChannelMapU (02H) at their power-on values (0210H, 0654H), which
  connect input n to phase n, so `pga_gain[p]` is the gain of phase `p`'s
  input. The firmware assembles MMode1 itself.
- `ugain`, `igain`: register codes, unsigned, 32768 (8000H, the power-on
  value) is unity. `igain` is stated against `i_scale_ratio` and `pga_gain`
  (see [Current scale](#current-scale-i_scale_ratio)); `ugain` does not
  depend on either.
- `uoffset`, `ioffset`, `poffset`, `qoffset`: output-register offsets per
  46103 §4.2.5 — `uoffset`/`ioffset` taken with the phase's voltage and
  current inputs at zero, `poffset`/`qoffset` with the current input at zero
  and `ref_voltage_mv` on the voltage inputs. `ioffset`, `poffset` and
  `qoffset` hold at the file's `igain` and `pga_gain`; the datasheet does not
  say where in the signal path the chip applies them, so this format defines
  no rule for moving them to another current gain. `uoffset` does not depend
  on the current scale.
- `pqgain`: energy gain, two's complement register code (46103 §4.2.7).
- `phi_cycles`: the phase delay of the board and chip, in cycles of
  2.048 MHz. Positive delays the current channel, negative the voltage
  channel; the PhiX code is `DelayCycles` = |value| in bits 7:0 and
  `DelayV` (bit 15) = 1 for a negative value. A CT's phase error belongs to
  the channel's CT setting in the firmware. The delay is fixed in time, so
  its angle holds at `line_freq_hz` only.
- `plconst`: the 32-bit PL_Constant, high word to PLconstH (31H), low word to
  PLconstL (32H); absent leaves the firmware's own value.
- `err_pf1_pct`, `err_pf05l_pct`, `err_worst_pct`: the station's acceptance
  results — active power error at the calibration point at PF 1 and at
  PF 0.5 inductive, and the worst error over the acceptance points — in
  percent of reading; informational.

## Reserved file name

`meter.cal` (fits the 15-character JEEFS name limit).

## Writing the file

1. Build the root object with every key, `format_version` 1,
   `board_serial` copied from the board header v4 of the same EEPROM.
2. Build the `atm90e32as` body: `pga_gain`, then the keys of each
   calibrated group; leave out the groups that were not calibrated.
3. Validate the object against
   [meter-calibration-v1.schema.json](meter-calibration-v1.schema.json).
4. Serialize it compactly as UTF-8; the result must not exceed 2048 bytes.
5. Store it as the JEEFS file `meter.cal`; its position in the file chain
   is free. Rewriting a calibration overwrites the file.

## Reading the file

A reader classifies what it finds into one of four outcomes — **no record**,
**corrupt**, **unsupported**, **foreign** — or takes the file. It checks in
this order and stops at the first outcome:

1. **No record** — the EEPROM carries no JEEFS header: the board header
   magic does not match (blank or erased medium).
2. **Unsupported** — the header version is other than 3 or 4: the
   obsolete v1 and v2 layouts and unknown versions are not read.
3. **Corrupt** — the board header fails its CRC.
4. **Unsupported** — `fs_version` is neither 0 nor 1. **No record** — it
   is 0.
5. Walk the file chain up to `meter.cal`; files after it are not visited.
   **Corrupt** — a file header on the way, `meter.cal`'s own included,
   fails its CRC or breaks the chain, or the `meter.cal` data fails the
   file CRC32. **No record** — the chain ends without `meter.cal`.
6. **No record** — the file data is all `0x00` or all `0xFF` (both "empty"
   per [header-common.md](header-common.md)).
7. **Corrupt** — the file is larger than 2048 bytes, starts with a
   byte-order mark, is not UTF-8 JSON per RFC 8259, has a duplicate key, or
   its root is not an object.
8. **Corrupt** — `format_version` is missing or not an integer.
   **Unsupported** — it is not 1.
9. **Corrupt** — `chip` is missing or not a string. **Unsupported** — it is
   not `"atm90e32as"`.
10. **Corrupt** — the file fails the version 1 schema, integers taken as
    above: a key missing, a wrong type, a value out of range, a character
    outside printable ASCII, an unknown key, a group with one of its two
    keys.
11. **Foreign** — the file belongs to another board: the board header is
    v3, whose serial may be a device serial, or `board_serial` differs from
    the header v4 `board_serial`. A reader
    built for one board model also reports a different `board_model` as
    foreign.
12. Otherwise the file is this board's: apply `pga_gain` and the groups
    present.

Tooling that sees only the file's bytes starts at step 6.
