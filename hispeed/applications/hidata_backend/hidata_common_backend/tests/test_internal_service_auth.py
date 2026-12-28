from applications.hidata_backend.hidata_common_backend.src.utils.internal_service_auth import (
    build_internal_signature,
)


def test_internal_signature_is_deterministic_and_body_bound() -> None:
    common = {
        "secret": "x" * 32,
        "timestamp": "1700000000",
        "method": "POST",
        "path": "/internal/media/files/resolve",
    }

    first = build_internal_signature(**common, body=b'{"file_ids":[1]}')
    second = build_internal_signature(**common, body=b'{"file_ids":[1]}')
    changed = build_internal_signature(**common, body=b'{"file_ids":[2]}')

    assert first == second
    assert first != changed
