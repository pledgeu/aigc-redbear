from datetime import UTC, datetime

from applications.hidata_aiend.src.provider.huoshanfangzhou.volcengine_signer import (
    VolcengineHmacSigner,
)


def test_signer_matches_iam_signature_with_offline_credentials() -> None:
    signer = VolcengineHmacSigner(
        access_key_id="offline-iam-test-id",
        secret_access_key="offline-iam-test-secret",
        region="cn-beijing",
        service="iam",
    )

    headers = signer.sign(
        method="GET",
        url=(
            "https://iam.volcengineapi.com/"
            "?Action=ListUsers&Version=2018-01-01&Limit=10&Offset=0"
        ),
        request_datetime=datetime(2024, 6, 19, 7, 13, 6, tzinfo=UTC),
        include_content_sha256=False,
    )

    assert headers["X-Date"] == "20240619T071306Z"
    assert "Credential=offline-iam-test-id/20240619/cn-beijing/iam/request" in headers["Authorization"]
    assert headers["Authorization"].endswith(
        "Signature=2246a9ccff3df6387e1a2a4bb4aaf1888ab7474761bd637a67c0a315b5f9caab"
    )
    assert "SignedHeaders=host;x-date" in headers["Authorization"]
