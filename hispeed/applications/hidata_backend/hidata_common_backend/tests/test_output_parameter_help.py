from copy import deepcopy

import pytest

from applications.hidata_backend.hidata_common_backend.src.service.open_publications import public_parameter_help


@pytest.mark.parametrize("model,field,hint", [
    ("doubao-seedream-5-5", "resolution", "2K"),
    ("muse-video", "resolution", "720p"),
    ("music", "sample_rate", "按需转码"),
    ("music", "duration", "目标时长"),
    ("music", "bitrate", "比特每秒"),
])
def test_output_help_preserves_published_contract(model, field, hint):
    schema = {"type": "object", "required": [field], "additionalProperties": False,
              "properties": {field: {"description": "old", "type": "string", "enum": ["a", "b"]},
                             "mode": {"default": "generate"}}}
    before = deepcopy(schema)
    info = {"id": model, "input_schema": schema, "parameters": schema["properties"]}
    public_parameter_help(info)
    assert schema == before
    assert info["parameters"] == info["input_schema"]["properties"]
    assert hint in info["parameters"][field]["description"]
    actual = deepcopy(info["input_schema"])
    actual["properties"][field]["description"] = "old"
    assert actual == before
    other = {"id": "some-other-model", "input_schema": schema, "parameters": schema["properties"]}
    public_parameter_help(other)
    assert other["input_schema"] == before
