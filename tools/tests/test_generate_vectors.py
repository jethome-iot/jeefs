# SPDX-License-Identifier: (GPL-2.0+ or Apache-2.0)
"""The signing vectors built by test-vectors/generate_vectors.py."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "test-vectors"


@pytest.fixture(scope="module")
def generator():
    spec = importlib.util.spec_from_file_location("generate_vectors", ROOT / "generate_vectors.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def signing_spec(mac):
    spec = json.loads((ROOT / "vectors" / "devid_signing_v4.json").read_text())
    spec["header"]["fields"]["mac"] = mac
    return spec


def test_empty_mac_is_zeros_in_the_message(generator):
    parts = generator.generate_signing(signing_spec(""))
    assert len(parts["signing_bytes"]) == 218
    assert parts["signing_bytes"] == parts["record"][:148] + parts["header"][108:178]


@pytest.mark.parametrize("mac", ["F0:57:8D:01:02", "F0:57:8D:01:02:03:04"])
def test_mac_of_wrong_length_refused(generator, mac):
    with pytest.raises(ValueError, match="mac"):
        generator.generate_signing(signing_spec(mac))
