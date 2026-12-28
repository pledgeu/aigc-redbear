import hashlib
import hmac
from datetime import UTC, datetime
from urllib.parse import parse_qsl, quote, urlsplit


class VolcengineHmacSigner:
    """
    火山引擎OpenAPI HMAC-SHA256签名器。

    签名过程遵循火山引擎API签名调用指南，密钥只参与内存计算，
    不写入日志或请求体。
    """

    ALGORITHM = "HMAC-SHA256"

    def __init__(
        self,
        *,
        access_key_id: str,
        secret_access_key: str,
        region: str,
        service: str,
    ) -> None:
        self.access_key_id = self._require_value(access_key_id, "access_key_id")
        self.secret_access_key = self._require_value(
            secret_access_key, "secret_access_key"
        )
        self.region = self._require_value(region, "region")
        self.service = self._require_value(service, "service")

    @staticmethod
    def _require_value(value: str, field_name: str) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError(f"{field_name}不能为空")

        return normalized

    @staticmethod
    def _sha256_hex(value: bytes) -> str:
        return hashlib.sha256(value).hexdigest()

    @staticmethod
    def _hmac_sha256(key: bytes, value: str) -> bytes:
        return hmac.new(key, value.encode("utf-8"), hashlib.sha256).digest()

    @staticmethod
    def _canonical_query(query: str) -> str:
        encoded_items = [
            (
                quote(key, safe="-_.~"),
                quote(value, safe="-_.~"),
            )
            for key, value in parse_qsl(query, keep_blank_values=True)
        ]
        encoded_items.sort()

        return "&".join(f"{key}={value}" for key, value in encoded_items)

    @staticmethod
    def _normalize_header_value(value: str) -> str:
        return " ".join(value.strip().split())

    def sign(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
        request_datetime: datetime | None = None,
        include_content_sha256: bool = True,
    ) -> dict[str, str]:
        """
        返回包含Host、X-Date、可选内容摘要和Authorization的签名请求头。
        """
        parsed_url = urlsplit(url)

        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("签名URL格式不正确")

        resolved_datetime = request_datetime or datetime.now(UTC)

        if resolved_datetime.tzinfo is None:
            raise ValueError("request_datetime必须包含时区")

        utc_datetime = resolved_datetime.astimezone(UTC)
        request_date = utc_datetime.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = utc_datetime.strftime("%Y%m%d")
        payload_hash = self._sha256_hex(body)

        signed_headers = {
            key.strip().lower(): self._normalize_header_value(value)
            for key, value in (headers or {}).items()
            if key.strip().lower() != "authorization"
        }
        signed_headers["host"] = parsed_url.netloc
        signed_headers["x-date"] = request_date

        if include_content_sha256:
            signed_headers["x-content-sha256"] = payload_hash

        sorted_header_names = sorted(signed_headers)
        canonical_headers = "".join(
            f"{name}:{signed_headers[name]}\n" for name in sorted_header_names
        )
        signed_header_names = ";".join(sorted_header_names)
        canonical_uri = quote(parsed_url.path or "/", safe="/-_.~")
        canonical_query = self._canonical_query(parsed_url.query)
        canonical_request = "\n".join(
            (
                method.strip().upper(),
                canonical_uri,
                canonical_query,
                canonical_headers,
                signed_header_names,
                payload_hash,
            )
        )
        credential_scope = f"{date_stamp}/{self.region}/{self.service}/request"
        string_to_sign = "\n".join(
            (
                self.ALGORITHM,
                request_date,
                credential_scope,
                self._sha256_hex(canonical_request.encode("utf-8")),
            )
        )
        date_key = self._hmac_sha256(self.secret_access_key.encode("utf-8"), date_stamp)
        region_key = self._hmac_sha256(date_key, self.region)
        service_key = self._hmac_sha256(region_key, self.service)
        signing_key = self._hmac_sha256(service_key, "request")
        signature = hmac.new(
            signing_key,
            string_to_sign.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        authorization = (
            f"{self.ALGORITHM} Credential={self.access_key_id}/"
            f"{credential_scope}, SignedHeaders={signed_header_names}, "
            f"Signature={signature}"
        )

        result_headers = {name.title(): value for name, value in signed_headers.items()}
        result_headers["Authorization"] = authorization

        return result_headers
