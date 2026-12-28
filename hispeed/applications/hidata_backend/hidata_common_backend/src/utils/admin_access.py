"""The management allowlist is independent of editable user display names."""

import os

ADMIN_ACCOUNTS = frozenset(
    value.strip() for value in os.environ.get(
        "ADMIN_ALLOWED_ACCOUNTS", os.environ.get("HISPEED_ADMIN_ACCOUNT", "")
    ).split(",") if value.strip()
)


def can_access_admin(user) -> bool:
    return bool(
        user is not None
        and user.status == 1
        and user.account in ADMIN_ACCOUNTS
        and user.role in {"admin", "super_admin"}
    )
