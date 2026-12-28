import json
import struct
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.utils.glb_validation import (
    validate_glb, read_model_bytes,
)


def glb(document):
    data = json.dumps(document).encode()
    data += b" " * (-len(data) % 4)
    return struct.pack("<IIIII", 0x46546C67, 2, 20 + len(data), len(data), 0x4E4F534A) + data


def test_self_contained_model_and_external_resource_rejection():
    document = {"asset": {"version": "2.0"}, "nodes": [{"name": "prop"}]}
    assert validate_glb(glb(document)) == document
    document["buffers"] = [{"uri": "https://example.com/buffer.bin"}]
    with pytest.raises(ValueError, match="外部资源"):
        validate_glb(glb(document))


@pytest.mark.parametrize("mutate", [lambda data: data[:-1], lambda data: b"fake" + data[4:], lambda data: data[:4] + struct.pack("<I", 1) + data[8:]])
def test_corrupt_glb_rejected(mutate):
    with pytest.raises(ValueError):
        validate_glb(mutate(glb({"asset": {"version": "2.0"}})))


@pytest.mark.parametrize("asset", [None, "2.0", [], {"version": "1.0"}])
def test_invalid_asset_metadata_is_a_validation_error(asset):
    with pytest.raises(ValueError):
        validate_glb(glb({"asset": asset}))


def test_owned_model_read_is_bounded_and_closes_sdk_stream():
    closed = []
    body = SimpleNamespace(iter_bytes=lambda: iter([b"abc", b"def"]), close=lambda: closed.append(True))
    assert read_model_bytes(body, 6) == b"abcdef"
    assert closed == [True]
    with pytest.raises(ValueError):
        read_model_bytes(body, 5)
    with pytest.raises(ValueError):
        read_model_bytes(body, 7)
    assert len(closed) == 3
