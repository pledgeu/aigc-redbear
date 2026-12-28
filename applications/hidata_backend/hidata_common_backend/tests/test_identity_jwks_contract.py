from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_canvas_backend.src.utils import (
    jwt_util as canvas_jwt,
)
from applications.hidata_backend.hidata_common_backend.src.main import app
from applications.hidata_backend.hidata_common_backend.src.utils import (
    jwt_util as common_jwt,
)


def _rsa_pem_pair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    return private_pem, public_pem


def test_common_publishes_identity_discovery_without_exposing_hmac_secret() -> None:
    client = TestClient(app)

    discovery = client.get("/.well-known/hidata-identity")
    jwks = client.get("/.well-known/jwks.json")

    assert discovery.status_code == 200
    assert discovery.json()["issuer"] == common_jwt.JWT_ISSUER
    assert discovery.json()["jwks_uri"].endswith("/.well-known/jwks.json")
    assert jwks.status_code == 200
    if common_jwt.JWT_ALGORITHM.startswith("HS"):
        assert jwks.json() == {"keys": []}


def test_common_rs256_token_is_verified_locally_by_canvas(monkeypatch) -> None:
    private_pem, public_pem = _rsa_pem_pair()
    key_id = "hidata-common-test-1"
    monkeypatch.setattr(common_jwt, "JWT_ALGORITHM", "RS256")
    monkeypatch.setattr(common_jwt, "JWT_KEY_ID", key_id)
    monkeypatch.setattr(common_jwt, "JWT_SIGNING_KEY", private_pem)
    monkeypatch.setattr(common_jwt, "JWT_VERIFICATION_KEY", public_pem)
    monkeypatch.setattr(canvas_jwt, "JWT_ALGORITHM", "RS256")
    monkeypatch.setattr(canvas_jwt, "JWT_KEY_ID", key_id)
    monkeypatch.setattr(canvas_jwt, "JWT_VERIFICATION_KEY", public_pem)

    token = common_jwt.create_access_token(user_id=81, account="rsa-user")
    claims = canvas_jwt.decode_access_token(token)
    jwks = common_jwt.get_jwks()

    assert claims["sub"] == "81"
    assert claims["iss"] == common_jwt.JWT_ISSUER
    assert "hidata_canvas_backend" in claims["aud"]
    assert jwks["keys"][0]["kid"] == key_id
    assert jwks["keys"][0]["alg"] == "RS256"
    assert "n" in jwks["keys"][0] and "e" in jwks["keys"][0]
    assert "d" not in jwks["keys"][0]
