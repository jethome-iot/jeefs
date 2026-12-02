# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
"""meter.cal format version 1 (docs/format/meter-calibration-v1.md): the
JSON Schema accepts the valid files and rejects each broken one for its
own reason, and every EEPROM image in test-vectors/metercal reads to the
outcome cases.json expects."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import copy
import re

import pytest
from jsonschema import Draft202012Validator

VECTORS = Path(__file__).resolve().parents[2] / "test-vectors" / "metercal"
sys.path.insert(0, str(VECTORS))

import generate_images  # noqa: E402
import reference_reader  # noqa: E402

SCHEMA = reference_reader.schema()
MANIFEST = generate_images.load_manifest()


FULL = json.loads((VECTORS / "files" / "full.json").read_text())


def _validate(obj) -> list:
    return list(reference_reader.StrictValidator(SCHEMA).iter_errors(obj))


def _errors(name: str) -> list:
    return _validate(json.loads((VECTORS / "files" / name).read_text()))


def test_schema_is_valid_draft_2020_12():
    Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("name", ["full.json", "minimal.json", "foreign_model.json"])
def test_valid_files(name):
    assert _errors(name) == []
    assert len((VECTORS / "files" / name).read_bytes()) <= reference_reader.MAX_SIZE


@pytest.mark.parametrize(
    "name, keyword, path",
    [
        ("missing_field.json", "required", []),
        ("wrong_type.json", "type", ["i_scale_ratio"]),
        ("incomplete_group.json", "dependentRequired", ["atm90e32as"]),
        ("unknown_key.json", "additionalProperties", ["atm90e32as"]),
    ],
)
def test_broken_files_fail_for_their_reason(name, keyword, path):
    errors = _errors(name)
    assert [(e.validator, list(e.absolute_path)) for e in errors] == [(keyword, path)]


def _set(path: str, value):
    obj = copy.deepcopy(FULL)
    *parents, last = path.split(".")
    node = obj
    for key in parents:
        node = node[key]
    if value is DELETE:
        del node[last]
    elif isinstance(last, str) and last.isdigit():
        node[int(last)] = value
    else:
        node[last] = value
    return obj


DELETE = object()


@pytest.mark.parametrize(
    "path, value",
    [
        ("atm90e32as.ugain", [0, 32768, 32768]),
        ("atm90e32as.igain", [65536, 32768, 32768]),
        ("atm90e32as.uoffset", [-32769, 0, 0]),
        ("atm90e32as.pqgain", [32768, 0, 0]),
        ("atm90e32as.phi_cycles", [256, 0, 0]),
        ("atm90e32as.phi_cycles", [-256, 0, 0]),
        ("atm90e32as.pga_gain", [3, 1, 1]),
        ("atm90e32as.pga_gain", [1, 1]),
        ("atm90e32as.pga_gain", DELETE),
        ("atm90e32as.plconst", 0),
        ("atm90e32as.plconst", 4294967296),
        ("atm90e32as.err_pf1_pct", [0, 0]),
        ("line_freq_hz", 55),
        ("i_scale_ratio", 0),
        ("ref_voltage_mv", 0),
        ("timestamp_unix_s", -1),
        ("line_verified", 1),
        ("board_serial", "X" * 33),
        ("board_serial", ""),
        ("board_model", "JXD\u00e9"),
        ("station_id", "ST\t01"),
        ("station_id", "ST01\n"),
        ("format_version", 1.0),
        ("i_scale_ratio", 1000.0),
        ("line_freq_hz", 50.0),
        ("atm90e32as.pga_gain", [2.0, 2, 4]),
        ("i_scale_ratio", 65536),
        ("ref_current_ua", 4294967296),
        ("operator_code", 4294967296),
        ("timestamp_unix_s", 9223372036854775808),
    ],
)
def test_schema_rejects_out_of_domain_values(path, value):
    assert _validate(_set(path, value)) != []


@pytest.mark.parametrize(
    "path, value",
    [
        ("atm90e32as.ugain", [1, 65535, 32768]),
        ("atm90e32as.uoffset", [-32768, 32767, 0]),
        ("atm90e32as.phi_cycles", [-255, 255, 0]),
        ("atm90e32as.pga_gain", [1, 2, 4]),
        ("atm90e32as.plconst", 4294967295),
        ("board_serial", "X" * 32),
        ("ref_instrument_id", ""),
        ("line_freq_hz", 60),
        ("i_scale_ratio", 65535),
        ("timestamp_unix_s", 9223372036854775807),
    ],
)
def test_schema_accepts_domain_edges(path, value):
    assert _validate(_set(path, value)) == []


@pytest.mark.parametrize(
    "data, outcome",
    [
        (b"\x00" * 16, "no_record"),
        (b"\xff" * 16, "no_record"),
        (b"[1]", "corrupt"),
        (b"\xef\xbb\xbf" + json.dumps(FULL).encode(), "corrupt"),
        (json.dumps(FULL).replace("-1.5", "Infinity").encode(), "corrupt"),
        (json.dumps(_set("format_version", 3)).encode(), "unsupported"),
        (json.dumps(_set("format_version", True)).encode(), "corrupt"),
        (json.dumps(_set("chip", None)).encode(), "corrupt"),
        (json.dumps(_set("chip", "hlw8032")).encode(), "unsupported"),
        (json.dumps(FULL).encode(), "ok"),
    ],
)
def test_file_outcomes(data, outcome):
    assert reference_reader.classify_file(data)[0] == outcome


@pytest.mark.parametrize("name", ["unknown_version.json", "unknown_chip.json"])
def test_unsupported_files_carry_another_key_set(name):
    obj = json.loads((VECTORS / "files" / name).read_text())
    assert "atm90e32as" not in obj
    assert reference_reader.classify_file(json.dumps(obj).encode())[0] == "unsupported"


def test_truncated_image_is_corrupt():
    image = (VECTORS / "images" / "ok_full.bin").read_bytes()
    assert reference_reader.classify_image(image[:128]) == "corrupt"
    assert reference_reader.classify_image(image[:8]) == "corrupt"
    assert reference_reader.classify_image(image[:9]) == "corrupt"
    assert reference_reader.classify_image(image[:4]) == "no_record"


@pytest.mark.parametrize("key", ["ugain", "igain", "uoffset", "ioffset", "poffset", "qoffset"])
def test_half_group_fails(key):
    assert _validate(_set(f"atm90e32as.{key}", DELETE)) != []


@pytest.mark.parametrize("key", [k for k in FULL if k != "atm90e32as"] + ["atm90e32as"])
def test_every_root_key_is_required(key):
    assert _validate(_set(key, DELETE)) != []


@pytest.mark.parametrize("path", ["extra", "atm90e32as.extra"])
def test_unknown_key_fails(path):
    assert _validate(_set(path, 1)) != []


def test_deep_nesting_is_corrupt():
    data = b"[" * 1024 + b"]" * 1024
    assert len(data) <= reference_reader.MAX_SIZE
    assert reference_reader.classify_file(data)[0] == "corrupt"


def _md_rows(heading: str) -> dict[str, list[str]]:
    """Key -> cells of the first table after a heading of the spec page."""
    text = (Path(reference_reader.SCHEMA_PATH).with_suffix("").with_suffix(".md")).read_text()
    section = text.split(heading, 1)[1]
    rows = {}
    for line in section.splitlines():
        if line.startswith("| `"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows[cells[0].strip("`")] = cells[1:]
        elif rows and not line.startswith("|"):
            break
    return rows


def _range(text: str):
    found = re.search(r"(-?\d+)\.\.(-?\d+)", text.replace("\u2212", "-"))
    return (int(found.group(1)), int(found.group(2))) if found else None


def _schema_type(prop: dict) -> str:
    if "$ref" in prop:
        return {"#/$defs/text": "string", "#/$defs/atm90e32as": "object"}[prop["$ref"]]
    if "type" in prop:
        return prop["type"]
    return type(prop["const"]).__name__.replace("str", "string")


def test_schema_follows_the_root_table():
    rows = _md_rows("## Root object")
    props = SCHEMA["properties"]
    assert set(rows) == set(props)
    for key, (json_type, meaning) in rows.items():
        assert _schema_type(props[key]) == json_type, key
        bounds = _range(meaning)
        if bounds:
            assert (props[key]["minimum"], props[key]["maximum"]) == bounds, key


def test_schema_follows_the_body_table():
    rows = _md_rows("## ATM90E32AS body")
    props = SCHEMA["$defs"]["atm90e32as"]["properties"]
    assert set(rows) == set(props)
    for key, (value, _register, group) in rows.items():
        prop = props[key]
        if "$ref" in prop:
            prop = SCHEMA["$defs"][prop["$ref"].rsplit("/", 1)[1]]
        item = prop.get("items", prop)
        assert value.startswith("3 ×") == ("items" in prop), key
        bounds = _range(value)
        if bounds:
            assert (item["minimum"], item["maximum"]) == bounds, key
        assert (key in SCHEMA["$defs"]["atm90e32as"]["required"]) == (group == "required"), key


def test_size_boundary_vectors():
    files = VECTORS / "files"
    assert len((files / "max_size.json").read_bytes()) == reference_reader.MAX_SIZE
    assert len((files / "too_large.json").read_bytes()) > reference_reader.MAX_SIZE
    padded = (files / "max_size.json").read_bytes()
    assert reference_reader.classify_file(padded)[0] == "ok"
    assert reference_reader.classify_file(padded[:-1] + b" }")[0] == "corrupt"


def test_full_file_covers_every_key():
    obj = json.loads((VECTORS / "files" / "full.json").read_text())
    assert set(obj) == set(SCHEMA["properties"])
    assert set(obj["atm90e32as"]) == set(SCHEMA["$defs"]["atm90e32as"]["properties"])


@pytest.mark.parametrize("case", MANIFEST["cases"], ids=lambda c: c["name"])
def test_image_outcome(case):
    image = generate_images.build_case(MANIFEST, case)
    assert (VECTORS / "images" / f"{case['name']}.bin").read_bytes() == image
    assert reference_reader.classify_image(image, MANIFEST["reader_board_model"]) == case["expected"]


def test_every_outcome_has_a_case():
    outcomes = {c["expected"] for c in MANIFEST["cases"]}
    assert outcomes == {"ok", "no_record", "corrupt", "unsupported", "foreign"}
