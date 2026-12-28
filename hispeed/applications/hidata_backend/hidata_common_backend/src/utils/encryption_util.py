from django.contrib.auth.hashers import (
    check_password,
    identify_hasher,
    make_password,
)


def generate_password_hash(password: str) -> str:
    """
    使用Argon2id生成密码哈希
    """
    if not password:
        raise ValueError("password不能为空")

    return make_password(password, hasher="argon2")


def verify_password(password: str, password_hash: str) -> bool:
    """
    验证用户密码
    """
    if not password or not password_hash:
        return False

    try:
        return check_password(password, password_hash)
    except (TypeError, ValueError):
        return False


def password_hash_needs_upgrade(password_hash: str) -> bool:
    """
    判断密码哈希参数是否需要升级
    """
    if not password_hash:
        return True

    try:
        hasher = identify_hasher(password_hash)
    except ValueError:
        return True

    return hasher.algorithm != "argon2" or hasher.must_update(password_hash)
