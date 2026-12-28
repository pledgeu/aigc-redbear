from threading import RLock
from typing import (
    Protocol,
    runtime_checkable,
)
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

from applications.hidata_backend.hidata_common_backend.src.provider.payment.payment_errors import (
    PaymentClientError,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentAlipayPreflightResponseSchema,
    PaymentChannelConfigStatusSchema,
    PaymentConfigStatusResponseSchema,
    PaymentProviderQueryResponseSchema,
    PaymentProviderRequestSchema,
    PaymentProviderResponseSchema,
    PaymentSafetyCapabilitySchema,
    PaymentSafetyStatusResponseSchema,
    PaymentWechatPayPreflightResponseSchema,
)


@runtime_checkable
class PaymentProvider(Protocol):
    """
    支付渠道适配器统一协议。

    支付宝、微信支付等适配器
    都必须实现该协议。
    """

    @property
    def channel(self) -> str:
        """
        返回支付渠道编码
        """
        ...

    def create_payment(
        self, request: PaymentProviderRequestSchema
    ) -> PaymentProviderResponseSchema:
        """
        向具体支付渠道发起支付
        """
        ...


@runtime_checkable
class QueryablePaymentProvider(Protocol):
    """
    Optional provider capability for querying a gateway payment by platform no.
    """

    def query_payment(self, payment_no: str) -> PaymentProviderQueryResponseSchema:
        """
        Query provider-side payment state after provider response verification.
        """
        ...


class PaymentClient:
    """
    统一支付客户端。

    负责：
    - 注册支付渠道；
    - 根据channel选择适配器；
    - 调用具体渠道；
    - 统一转换客户端异常。
    """

    def __init__(self):
        self._providers: dict[
            str,
            PaymentProvider,
        ] = {}

        self._lock = RLock()

    @staticmethod
    def _normalize_channel(channel: str) -> str:
        """
        标准化支付渠道编码
        """
        if not channel:
            raise PaymentClientError(
                message="支付渠道不能为空",
                error_code=("INVALID_PAYMENT_CHANNEL"),
                status_code=400,
            )

        channel = channel.strip().lower()

        if not channel:
            raise PaymentClientError(
                message="支付渠道不能为空",
                error_code=("INVALID_PAYMENT_CHANNEL"),
                status_code=400,
            )

        return channel

    def register(self, provider: PaymentProvider, replace: bool = False) -> None:
        """
        注册支付渠道适配器。

        replace=False时禁止静默覆盖，
        避免重复配置导致渠道错乱。
        """
        if not isinstance(provider, PaymentProvider):
            raise PaymentClientError(
                message="支付渠道适配器不符合协议",
                error_code=("INVALID_PAYMENT_PROVIDER"),
                status_code=500,
            )

        channel = self._normalize_channel(provider.channel)

        with self._lock:
            if channel in self._providers and not replace:
                raise PaymentClientError(
                    message=(f"支付渠道已注册：{channel}"),
                    error_code=("PAYMENT_PROVIDER_EXISTS"),
                    status_code=500,
                )

            self._providers[channel] = provider

    def unregister(self, channel: str) -> None:
        """
        注销支付渠道适配器
        """
        channel = self._normalize_channel(channel)

        with self._lock:
            self._providers.pop(channel, None)

    def get_supported_channels(self) -> list[str]:
        """
        获取当前已注册支付渠道
        """
        with self._lock:
            return sorted(self._providers.keys())

    def _get_provider(self, channel: str) -> PaymentProvider:
        """
        获取指定支付渠道适配器
        """
        channel = self._normalize_channel(channel)

        with self._lock:
            provider = self._providers.get(channel)

        if not provider:
            raise PaymentClientError(
                message=(f"暂不支持支付渠道：{channel}"),
                error_code=("UNSUPPORTED_PAYMENT_CHANNEL"),
                status_code=400,
            )

        return provider

    def create_payment(
        self, request: PaymentProviderRequestSchema
    ) -> PaymentProviderResponseSchema:
        """
        通过指定渠道发起支付
        """
        channel = self._normalize_channel(request.channel)

        provider = self._get_provider(channel)

        try:
            response = provider.create_payment(request)

        except PaymentClientError:
            raise

        except Exception as exc:
            raise PaymentClientError(
                message="调用支付渠道失败",
                error_code=("PAYMENT_PROVIDER_ERROR"),
                status_code=502,
            ) from exc

        response_channel = self._normalize_channel(response.channel)

        if response_channel != channel:
            raise PaymentClientError(
                message="支付渠道响应不匹配",
                error_code=("PAYMENT_CHANNEL_MISMATCH"),
                status_code=502,
            )

        return response

    def query_payment(
        self, channel: str, payment_no: str
    ) -> PaymentProviderQueryResponseSchema:
        """
        Query a provider payment through a channel that supports reconciliation.
        """
        channel = self._normalize_channel(channel)
        provider = self._get_provider(channel)

        if not isinstance(provider, QueryablePaymentProvider):
            raise PaymentClientError(
                message=f"Payment query is not supported for channel: {channel}",
                error_code="PAYMENT_QUERY_UNSUPPORTED",
                status_code=400,
            )

        try:
            response = provider.query_payment(payment_no)

        except PaymentClientError:
            raise

        except Exception as exc:
            raise PaymentClientError(
                message="Querying payment gateway failed",
                error_code="PAYMENT_QUERY_PROVIDER_ERROR",
                status_code=502,
            ) from exc

        response_channel = self._normalize_channel(response.channel)

        if response_channel != channel:
            raise PaymentClientError(
                message="Payment query channel response mismatch",
                error_code="PAYMENT_QUERY_CHANNEL_MISMATCH",
                status_code=502,
            )

        return response


def _is_enabled(value: str | None) -> bool:
    """
    将环境变量字符串转换为布尔值
    """
    return (value or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


ALIPAY_REQUIRED_SETTINGS = {
    "ALIPAY_APP_ID": "ALIPAY_APP_ID",
    "ALIPAY_PRIVATE_KEY": "ALIPAY_PRIVATE_KEY",
    "ALIPAY_PUBLIC_KEY": "ALIPAY_PUBLIC_KEY",
    "ALIPAY_GATEWAY_URL": "ALIPAY_GATEWAY_URL",
    "ALIPAY_NOTIFY_URL": "ALIPAY_NOTIFY_URL",
    "ALIPAY_RETURN_URL": "ALIPAY_RETURN_URL",
    "ALIPAY_METHOD": "ALIPAY_METHOD",
    "ALIPAY_PRODUCT_CODE": "ALIPAY_PRODUCT_CODE",
}

WECHAT_PAY_REQUIRED_SETTINGS = {
    "WECHAT_PAY_APP_ID": "WECHAT_PAY_APP_ID",
    "WECHAT_PAY_MCH_ID": "WECHAT_PAY_MCH_ID",
    "WECHAT_PAY_MCH_SERIAL_NO": "WECHAT_PAY_MCH_SERIAL_NO",
    "WECHAT_PAY_MCH_PRIVATE_KEY": "WECHAT_PAY_MCH_PRIVATE_KEY",
    "WECHAT_PAY_PLATFORM_PUBLIC_KEY": "WECHAT_PAY_PLATFORM_PUBLIC_KEY",
    "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID": "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID",
    "WECHAT_PAY_API_V3_KEY": "WECHAT_PAY_API_V3_KEY",
    "WECHAT_PAY_NOTIFY_URL": "WECHAT_PAY_NOTIFY_URL",
    "WECHAT_PAY_GATEWAY_URL": "WECHAT_PAY_GATEWAY_URL",
    "WECHAT_PAY_TRADE_TYPE": "WECHAT_PAY_TRADE_TYPE",
}


def _missing_settings(settings, mapping: dict[str, str]) -> list[str]:
    missing = []
    for public_name, setting_name in mapping.items():
        value = getattr(settings, setting_name, None)
        if not str(value or "").strip():
            missing.append(public_name)
    return missing


def _url_errors(settings, channel: str) -> list[str]:
    environment = (settings.APP_ENV or "").strip().lower()
    url_settings = {
        "alipay": ["ALIPAY_GATEWAY_URL", "ALIPAY_NOTIFY_URL", "ALIPAY_RETURN_URL"],
        "wechat_pay": ["WECHAT_PAY_GATEWAY_URL", "WECHAT_PAY_NOTIFY_URL"],
    }.get(channel, [])
    errors = []

    for setting_name in url_settings:
        value = str(getattr(settings, setting_name, "") or "").strip()
        if not value:
            continue
        if not value.startswith(("http://", "https://")):
            errors.append(f"{setting_name} must start with http:// or https://")
            continue
        if environment == "production" and not value.startswith("https://"):
            errors.append(f"{setting_name} must use https:// in production")

    return errors


def _is_public_https_url(value: str | None) -> bool:
    parsed_url = urlparse(str(value or "").strip())
    if parsed_url.scheme != "https":
        return False

    hostname = (parsed_url.hostname or "").lower()
    if not hostname:
        return False

    return hostname not in {"127.0.0.1", "localhost", "::1"}


def _url_with_query_param(url: str | None, key: str, value: str) -> str:
    parsed_url = urlsplit(str(url or "").strip())
    query = dict(parse_qsl(parsed_url.query, keep_blank_values=True))
    query[key] = value
    return urlunsplit(
        (
            parsed_url.scheme,
            parsed_url.netloc,
            parsed_url.path,
            urlencode(query),
            parsed_url.fragment,
        )
    )


def _wechat_pay_value_errors(settings) -> list[str]:
    errors = []

    api_v3_key = str(settings.WECHAT_PAY_API_V3_KEY or "").strip()
    api_v3_key_bytes = len(api_v3_key.encode("utf-8"))
    if api_v3_key and api_v3_key_bytes != 32:
        errors.append(
            "WECHAT_PAY_API_V3_KEY must be exactly 32 bytes "
            f"(current: {api_v3_key_bytes} bytes)"
        )

    trade_type = str(settings.WECHAT_PAY_TRADE_TYPE or "").strip().upper()
    if trade_type and trade_type != "NATIVE":
        errors.append("WECHAT_PAY_TRADE_TYPE must be NATIVE")

    return errors


def _alipay_value_errors(settings) -> list[str]:
    errors = []
    method = str(settings.ALIPAY_METHOD or "").strip()
    product_code = str(settings.ALIPAY_PRODUCT_CODE or "").strip()

    if method and method != "alipay.trade.page.pay":
        errors.append(
            "ALIPAY_METHOD must be alipay.trade.page.pay for website checkout"
        )
    if product_code and product_code != "FAST_INSTANT_TRADE_PAY":
        errors.append(
            "ALIPAY_PRODUCT_CODE must be FAST_INSTANT_TRADE_PAY for website checkout"
        )

    return errors


def get_payment_config_status() -> PaymentConfigStatusResponseSchema:
    """
    Return payment configuration readiness without exposing secrets.
    """
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    environment = (settings.APP_ENV or "").strip().lower()
    mock_enabled = bool(settings.PAYMENT_MOCK_ENABLED)
    sandbox_enabled = _is_enabled(settings.PAYMENT_SANDBOX_ENABLED)

    alipay_missing = _missing_settings(settings, ALIPAY_REQUIRED_SETTINGS)
    wechat_missing = _missing_settings(settings, WECHAT_PAY_REQUIRED_SETTINGS)
    alipay_errors = [
        *_url_errors(settings, "alipay"),
        *_alipay_value_errors(settings),
    ]
    wechat_errors = [
        *_url_errors(settings, "wechat_pay"),
        *_wechat_pay_value_errors(settings),
    ]

    channels = [
        PaymentChannelConfigStatusSchema(
            channel="alipay",
            enabled=bool(settings.ALIPAY_ENABLED),
            ready=(not alipay_missing and not alipay_errors) or mock_enabled,
            mode="mock" if mock_enabled else "gateway",
            missing=alipay_missing,
        ),
        PaymentChannelConfigStatusSchema(
            channel="wechat_pay",
            enabled=bool(settings.WECHAT_PAY_ENABLED),
            ready=(not wechat_missing and not wechat_errors) or mock_enabled,
            mode="mock" if mock_enabled else "gateway",
            missing=wechat_missing,
        ),
        PaymentChannelConfigStatusSchema(
            channel="sandbox",
            enabled=sandbox_enabled,
            ready=sandbox_enabled,
            mode="sandbox",
            missing=[] if sandbox_enabled else ["PAYMENT_SANDBOX_ENABLED"],
        ),
    ]

    return PaymentConfigStatusResponseSchema(
        environment=environment,
        mock_enabled=mock_enabled,
        sandbox_enabled=sandbox_enabled,
        channels=channels,
    )


def validate_standalone_payment_urls(settings) -> None:
    """Keep hosted checkout and signed notifications on this instance's wallet."""
    if (settings.APP_ENV or "").strip().lower() != "production":
        return
    origin = (settings.PAYMENT_PUBLIC_BASE_URL or "").strip().rstrip("/")
    parsed = urlsplit(origin)
    if (
        not _is_public_https_url(origin)
        or parsed.username is not None
        or parsed.password is not None
        or origin != f"https://{parsed.netloc}"
        or origin != (settings.AUTH_PUBLIC_BASE_URL or "").strip().rstrip("/")
    ):
        raise RuntimeError("PAYMENT_PUBLIC_BASE_URL must match the standalone HTTPS origin")
    expected = {}
    if settings.ALIPAY_ENABLED:
        expected.update(
            ALIPAY_NOTIFY_URL=f"{origin}/api/orders/payments/notify/alipay",
            ALIPAY_RETURN_URL=f"{origin}/payment/result",
        )
    if settings.WECHAT_PAY_ENABLED:
        expected["WECHAT_PAY_NOTIFY_URL"] = f"{origin}/api/orders/payments/notify/wechat_pay"
    for name, url in expected.items():
        if (getattr(settings, name, "") or "").strip() != url:
            raise RuntimeError(f"{name} must target the standalone HiSpeed route {url}")


def validate_payment_gateway_settings() -> None:
    """
    Fail fast when production enables a real payment channel without credentials.
    """
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    environment = (settings.APP_ENV or "").strip().lower()
    if environment != "production":
        return

    if settings.ALIPAY_ENABLED:
        missing = _missing_settings(settings, ALIPAY_REQUIRED_SETTINGS)
        if missing:
            raise RuntimeError(
                "ALIPAY_ENABLED is true but settings are missing: " + ", ".join(missing)
            )
        url_errors = _url_errors(settings, "alipay")
        value_errors = _alipay_value_errors(settings)
        if url_errors or value_errors:
            raise RuntimeError(
                "Alipay settings are invalid: "
                + "; ".join([*url_errors, *value_errors])
            )

    if settings.WECHAT_PAY_ENABLED:
        missing = _missing_settings(settings, WECHAT_PAY_REQUIRED_SETTINGS)
        if missing:
            raise RuntimeError(
                "WECHAT_PAY_ENABLED is true but settings are missing: "
                + ", ".join(missing)
            )
        url_errors = _url_errors(settings, "wechat_pay")
        value_errors = _wechat_pay_value_errors(settings)
        if url_errors or value_errors:
            raise RuntimeError(
                "WeChat Pay settings are invalid: "
                + "; ".join([*url_errors, *value_errors])
            )

    if not settings.ALIPAY_ENABLED and not settings.WECHAT_PAY_ENABLED:
        raise RuntimeError(
            "At least one real payment channel must be enabled in production"
        )


def get_payment_safety_status() -> PaymentSafetyStatusResponseSchema:
    """
    Return public-safe payment safety controls for rollout checks.
    """
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    environment = (settings.APP_ENV or "").strip().lower()
    return PaymentSafetyStatusResponseSchema(
        environment=environment,
        production_strict=environment == "production",
        capabilities=[
            PaymentSafetyCapabilitySchema(
                name="provider_signature_verification",
                enabled=True,
                description="Alipay RSA2 and WeChat Pay API v3 callback signatures are verified before settlement.",
            ),
            PaymentSafetyCapabilitySchema(
                name="amount_currency_channel_match",
                enabled=True,
                description="Callback channel, amount, and currency must match the stored payment record.",
            ),
            PaymentSafetyCapabilitySchema(
                name="settlement_idempotency",
                enabled=True,
                description="Repeated success callbacks for the same payment return the existing success result.",
            ),
            PaymentSafetyCapabilitySchema(
                name="alipay_trade_query_reconciliation",
                enabled=True,
                description="A user's Alipay payment can be reconciled through the official trade query API when async notify is delayed.",
            ),
            PaymentSafetyCapabilitySchema(
                name="wechat_pay_transaction_query_reconciliation",
                enabled=True,
                description="A user's WeChat Pay payment can be reconciled through the official transaction query API when async notify is delayed.",
            ),
            PaymentSafetyCapabilitySchema(
                name="third_party_trade_no_uniqueness",
                enabled=True,
                description="The same provider transaction id cannot settle a different payment.",
            ),
            PaymentSafetyCapabilitySchema(
                name="expired_order_rejection",
                enabled=True,
                description="Payments completed after order expiry are rejected by settlement.",
            ),
            PaymentSafetyCapabilitySchema(
                name="redacted_audit_logging",
                enabled=True,
                description="Callback verification and settlement audit events redact signatures, keys, tokens, and encrypted resources.",
            ),
            PaymentSafetyCapabilitySchema(
                name="production_mock_sandbox_guard",
                enabled=environment == "production",
                description="Production startup rejects payment mock mode and sandbox mode.",
            ),
            PaymentSafetyCapabilitySchema(
                name="production_gateway_config_guard",
                enabled=environment == "production",
                description="Production startup rejects enabled real channels with missing gateway credentials.",
            ),
        ],
    )


def get_alipay_preflight_status() -> PaymentAlipayPreflightResponseSchema:
    """
    Return public-safe diagnostics for Alipay page-pay rollout.
    """
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    environment = (settings.APP_ENV or "").strip().lower()
    missing = _missing_settings(settings, ALIPAY_REQUIRED_SETTINGS)
    errors = [
        *_url_errors(settings, "alipay"),
        *_alipay_value_errors(settings),
    ]
    mock_enabled = bool(settings.PAYMENT_MOCK_ENABLED)
    callback_url_publicly_reachable = _is_public_https_url(settings.ALIPAY_NOTIFY_URL)
    warnings = []
    if not mock_enabled and not callback_url_publicly_reachable:
        warnings.append(
            "ALIPAY_NOTIFY_URL should be a public HTTPS URL for real payment callbacks"
        )
    if not mock_enabled:
        warnings.append(
            "Alipay app must be online in Alipay Open Platform before calling the production gateway"
        )

    return PaymentAlipayPreflightResponseSchema(
        channel="alipay",
        environment=environment,
        enabled=bool(settings.ALIPAY_ENABLED),
        ready=(not missing and not errors) or mock_enabled,
        mode="mock" if mock_enabled else "gateway",
        gateway_url=_url_with_query_param(
            settings.ALIPAY_GATEWAY_URL, "charset", "utf-8"
        ),
        request_method="POST",
        alipay_method=settings.ALIPAY_METHOD,
        product_code=settings.ALIPAY_PRODUCT_CODE,
        notify_url=settings.ALIPAY_NOTIFY_URL,
        return_url=settings.ALIPAY_RETURN_URL,
        callback_url_publicly_reachable=callback_url_publicly_reachable,
        supports_one_cent_test=True,
        required_config=list(ALIPAY_REQUIRED_SETTINGS.keys()),
        missing=missing,
        request_parameter_names=[
            "app_id",
            "method",
            "format",
            "charset",
            "sign_type",
            "timestamp",
            "version",
            "notify_url",
            "return_url",
            "biz_content",
            "sign",
        ],
        biz_content_fields=[
            "out_trade_no",
            "product_code",
            "total_amount",
            "subject",
            "time_expire",
        ],
        errors=errors,
        warnings=warnings,
    )


def get_wechat_pay_preflight_status() -> PaymentWechatPayPreflightResponseSchema:
    """
    Return public-safe diagnostics for WeChat Pay Native rollout.
    """
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    environment = (settings.APP_ENV or "").strip().lower()
    missing = _missing_settings(settings, WECHAT_PAY_REQUIRED_SETTINGS)
    errors = [
        *_url_errors(settings, "wechat_pay"),
        *_wechat_pay_value_errors(settings),
    ]
    mock_enabled = bool(settings.PAYMENT_MOCK_ENABLED)
    api_v3_key = str(settings.WECHAT_PAY_API_V3_KEY or "").strip()
    api_v3_key_actual_bytes = len(api_v3_key.encode("utf-8")) if api_v3_key else None
    callback_url_publicly_reachable = _is_public_https_url(
        settings.WECHAT_PAY_NOTIFY_URL
    )
    warnings = []
    if not mock_enabled and not callback_url_publicly_reachable:
        warnings.append(
            "WECHAT_PAY_NOTIFY_URL should be a public HTTPS URL for real payment callbacks"
        )
    if not mock_enabled:
        warnings.append(
            "WeChat Pay merchant platform must authorize the configured AppID for the configured mchid before Native payment can create a transaction"
        )

    return PaymentWechatPayPreflightResponseSchema(
        channel="wechat_pay",
        environment=environment,
        enabled=bool(settings.WECHAT_PAY_ENABLED),
        ready=(not missing and not errors) or mock_enabled,
        mode="mock" if mock_enabled else "gateway",
        gateway_url=settings.WECHAT_PAY_GATEWAY_URL,
        notify_url=settings.WECHAT_PAY_NOTIFY_URL,
        callback_url_publicly_reachable=callback_url_publicly_reachable,
        trade_type=settings.WECHAT_PAY_TRADE_TYPE,
        supports_one_cent_test=True,
        api_v3_key_expected_bytes=32,
        api_v3_key_actual_bytes=api_v3_key_actual_bytes,
        required_config=list(WECHAT_PAY_REQUIRED_SETTINGS.keys()),
        missing=missing,
        request_endpoint="/v3/pay/transactions/native",
        request_parameter_names=[
            "appid",
            "mchid",
            "description",
            "out_trade_no",
            "time_expire",
            "notify_url",
            "amount",
        ],
        notification_header_names=[
            "Wechatpay-Timestamp",
            "Wechatpay-Nonce",
            "Wechatpay-Signature",
            "Wechatpay-Serial",
        ],
        errors=errors,
        warnings=warnings,
    )


def register_configured_payment_providers() -> None:
    """
    根据配置注册支付渠道。

    以后接入支付宝、微信支付时，
    在这里按照各自开关注册适配器。
    """
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    mock_mode_enabled = settings.PAYMENT_MOCK_ENABLED

    if settings.PAYMENT_MOCK_ENABLED:
        from applications.hidata_backend.hidata_common_backend.src.provider.payment.mock_payment import (
            MockPaymentProvider,
        )

        for channel in ("alipay", "wechat_pay"):
            if channel not in payment_client.get_supported_channels():
                payment_client.register(MockPaymentProvider(channel))

    if _is_enabled(settings.PAYMENT_SANDBOX_ENABLED):
        from applications.hidata_backend.hidata_common_backend.src.provider.payment.sandbox_payment import (
            SandboxPaymentProvider,
        )

        if (
            SandboxPaymentProvider.CHANNEL
            not in payment_client.get_supported_channels()
        ):
            payment_client.register(SandboxPaymentProvider())

    if settings.ALIPAY_ENABLED and not mock_mode_enabled:
        from applications.hidata_backend.hidata_common_backend.src.provider.payment.alipay_payment import (
            AlipayPaymentProvider,
        )

        payment_client.register(AlipayPaymentProvider(), replace=True)

    if settings.WECHAT_PAY_ENABLED and not mock_mode_enabled:
        from applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment import (
            WechatPayProvider,
        )

        payment_client.register(WechatPayProvider(), replace=True)


payment_client = PaymentClient()

register_configured_payment_providers()
