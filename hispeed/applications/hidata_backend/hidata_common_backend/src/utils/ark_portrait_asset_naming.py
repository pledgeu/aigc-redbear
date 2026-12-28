import re
import secrets
import time
from dataclasses import dataclass

CROCKFORD_BASE32_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
RECOVERY_KEY_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
SHA256_PATTERN = re.compile(r"^[0-9A-Fa-f]{64}$")
PROVIDER_ASSET_NAME_PATTERN = re.compile(
    r"^HD1-(?P<environment>[PSD])-(?P<kind>[VR])-"
    r"(?P<owner>U[1-9][0-9]{0,18}|S0|X0)-"
    r"(?P<recovery>[0-9A-HJKMNP-TV-Z]{26})-"
    r"(?P<checksum>[0-9A-F]{8})$"
)


@dataclass(frozen=True, slots=True)
class ProviderAssetIdentity:
    """
    从火山方舟机器恢复名称解析出的资产身份。
    """

    environment_code: str
    portrait_kind: str
    owner_user_id: int | None
    visibility: str
    recovery_key: str
    checksum_prefix: str


def generate_recovery_key(
    timestamp_ms: int | None = None,
    random_bytes: bytes | None = None,
) -> str:
    """
    生成符合数据库约束的26位Crockford Base32 ULID。

    timestamp_ms和random_bytes参数用于确定性测试；业务代码应使用默认值。
    """
    resolved_timestamp = (
        time.time_ns() // 1_000_000 if timestamp_ms is None else timestamp_ms
    )

    if not 0 <= resolved_timestamp < 2**48:
        raise ValueError("ULID时间戳超出48位范围")

    resolved_random = secrets.token_bytes(10) if random_bytes is None else random_bytes

    if len(resolved_random) != 10:
        raise ValueError("ULID随机部分必须是10字节")

    value = (resolved_timestamp << 80) | int.from_bytes(resolved_random, "big")
    encoded = [CROCKFORD_BASE32_ALPHABET[0]] * 26

    for index in range(25, -1, -1):
        encoded[index] = CROCKFORD_BASE32_ALPHABET[value & 31]
        value >>= 5

    return "".join(encoded)


def build_provider_asset_name(
    *,
    environment_code: str,
    portrait_kind: str,
    recovery_key: str,
    source_checksum: str,
    owner_user_id: int | None,
    visibility: str = "private",
) -> str:
    """
    构建不超过64字符的火山方舟机器恢复名称。

    用户上传的人像使用U{user_id}；平台公共资产使用S0；
    无所有者的外部共享授权资产使用X0。
    """
    normalized_environment = environment_code.strip().upper()

    if normalized_environment not in {"P", "S", "D"}:
        raise ValueError("environment_code必须是P、S或D")

    normalized_kind = portrait_kind.strip().lower()
    kind_code = {"virtual": "V", "real": "R"}.get(normalized_kind)

    if kind_code is None:
        raise ValueError("portrait_kind必须是virtual或real")

    normalized_recovery_key = recovery_key.strip().upper()

    if not RECOVERY_KEY_PATTERN.fullmatch(normalized_recovery_key):
        raise ValueError("recovery_key必须是26位Crockford Base32 ULID")

    normalized_checksum = source_checksum.strip().upper()

    if not SHA256_PATTERN.fullmatch(normalized_checksum):
        raise ValueError("source_checksum必须是64位SHA-256十六进制字符串")

    normalized_visibility = visibility.strip().lower()

    if owner_user_id is not None:
        if owner_user_id <= 0:
            raise ValueError("owner_user_id必须大于0")
        if normalized_visibility not in {"private", "shared"}:
            raise ValueError("有所有者的资产只能是private或shared")

        owner_code = f"U{owner_user_id}"
    elif normalized_visibility == "system":
        owner_code = "S0"
    elif normalized_visibility == "shared":
        owner_code = "X0"
    else:
        raise ValueError("无所有者的资产只能是shared或system")

    asset_name = (
        f"HD1-{normalized_environment}-{kind_code}-{owner_code}-"
        f"{normalized_recovery_key}-{normalized_checksum[:8]}"
    )

    if len(asset_name) > 64:
        raise ValueError("生成的provider_asset_name超过64字符")

    return asset_name


def build_idempotency_key(recovery_key: str) -> str:
    """
    根据永久恢复编号构建稳定的素材创建幂等键。
    """
    normalized_recovery_key = recovery_key.strip().upper()

    if not RECOVERY_KEY_PATTERN.fullmatch(normalized_recovery_key):
        raise ValueError("recovery_key必须是26位Crockford Base32 ULID")

    return f"ark:create:{normalized_recovery_key}"


def parse_provider_asset_name(asset_name: str) -> ProviderAssetIdentity:
    """
    解析火山方舟机器恢复名称，用于远端对账和灾难恢复。
    """
    match = PROVIDER_ASSET_NAME_PATTERN.fullmatch(asset_name.strip().upper())

    if match is None:
        raise ValueError("provider_asset_name不符合HD1命名协议")

    owner_code = match.group("owner")

    if owner_code.startswith("U"):
        owner_user_id = int(owner_code[1:])
        visibility = "private"
    elif owner_code == "S0":
        owner_user_id = None
        visibility = "system"
    else:
        owner_user_id = None
        visibility = "shared"

    return ProviderAssetIdentity(
        environment_code=match.group("environment"),
        portrait_kind=("virtual" if match.group("kind") == "V" else "real"),
        owner_user_id=owner_user_id,
        visibility=visibility,
        recovery_key=match.group("recovery"),
        checksum_prefix=match.group("checksum"),
    )
