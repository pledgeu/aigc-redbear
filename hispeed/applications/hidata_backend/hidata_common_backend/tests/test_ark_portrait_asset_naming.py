import pytest

from applications.hidata_backend.hidata_common_backend.src.utils.ark_portrait_asset_naming import (
    build_idempotency_key,
    build_provider_asset_name,
    generate_recovery_key,
    parse_provider_asset_name,
)

RECOVERY_KEY = "01JMEZ5CQ3H2G4N8W6K9T7R1XA"
CHECKSUM = "7f4a2d9c" + ("0" * 56)


def test_generate_recovery_key_uses_ulid_layout() -> None:
    recovery_key = generate_recovery_key(timestamp_ms=0, random_bytes=b"\0" * 10)

    assert recovery_key == "0" * 26


def test_generate_recovery_key_rejects_invalid_random_length() -> None:
    with pytest.raises(ValueError, match="10字节"):
        generate_recovery_key(timestamp_ms=0, random_bytes=b"short")


def test_build_and_parse_private_virtual_portrait_name() -> None:
    asset_name = build_provider_asset_name(
        environment_code="p",
        portrait_kind="virtual",
        recovery_key=RECOVERY_KEY,
        source_checksum=CHECKSUM,
        owner_user_id=42,
    )

    assert asset_name == ("HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C")
    assert len(asset_name) <= 64

    identity = parse_provider_asset_name(asset_name)

    assert identity.environment_code == "P"
    assert identity.portrait_kind == "virtual"
    assert identity.owner_user_id == 42
    assert identity.visibility == "private"
    assert identity.recovery_key == RECOVERY_KEY
    assert identity.checksum_prefix == "7F4A2D9C"


@pytest.mark.parametrize(
    ("visibility", "expected_owner_code"),
    (("system", "S0"), ("shared", "X0")),
)
def test_build_ownerless_asset_name(
    visibility: str,
    expected_owner_code: str,
) -> None:
    asset_name = build_provider_asset_name(
        environment_code="S",
        portrait_kind="real",
        recovery_key=RECOVERY_KEY,
        source_checksum=CHECKSUM,
        owner_user_id=None,
        visibility=visibility,
    )

    assert f"-R-{expected_owner_code}-" in asset_name


def test_build_provider_asset_name_rejects_invalid_checksum() -> None:
    with pytest.raises(ValueError, match="SHA-256"):
        build_provider_asset_name(
            environment_code="P",
            portrait_kind="virtual",
            recovery_key=RECOVERY_KEY,
            source_checksum="not-a-checksum",
            owner_user_id=42,
        )


def test_build_idempotency_key_is_stable() -> None:
    assert build_idempotency_key(RECOVERY_KEY.lower()) == (
        "ark:create:01JMEZ5CQ3H2G4N8W6K9T7R1XA"
    )


def test_parse_provider_asset_name_rejects_unknown_protocol() -> None:
    with pytest.raises(ValueError, match="HD1"):
        parse_provider_asset_name("user-42-avatar")
