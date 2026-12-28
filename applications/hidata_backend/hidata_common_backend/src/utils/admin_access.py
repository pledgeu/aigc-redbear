"""The management allowlist is independent of editable user display names."""

from unicodedata import normalize

from applications.hidata_backend.hidata_common_backend.src.config.env import get_env

ADMIN_ACCOUNTS = frozenset(
    value.strip()
    for value in get_env("ADMIN_ALLOWED_ACCOUNTS", "").split(",")
    if value.strip()
)


def is_reserved_account(account: str) -> bool:
    """Protect case and full-width variants without granting them access."""
    candidate = normalize("NFKC", account.strip()).casefold()
    return any(candidate == normalize("NFKC", value).casefold() for value in ADMIN_ACCOUNTS)


def can_access_admin(user) -> bool:
    return bool(
        user is not None
        and user.status == 1
        and user.account in ADMIN_ACCOUNTS
        and user.role in {"admin", "super_admin"}
    )
