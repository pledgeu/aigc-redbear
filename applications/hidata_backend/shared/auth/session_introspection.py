"""Online session checks after each service has verified its own JWT audience.

No positive cache: revocations take effect on the next authenticated request.
The user's signed access token authenticates the check; no extra service secret
or database credentials are distributed to independently deployed services.
"""

from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException


def validate_remote_session(token: str, payload: dict, base_url: str) -> None:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(503, "会话验证服务配置无效")
    if not payload.get("sid") or type(payload.get("sv")) is not int:
        raise HTTPException(401, "请重新登录以创建持久会话")
    try:
        # trust_env=False prevents tokens being forwarded through ambient proxies.
        with httpx.Client(
            timeout=3.0, trust_env=False, follow_redirects=False
        ) as client:
            response = client.get(
                base_url.rstrip("/") + "/api/auth/session-status",
                cookies={"access_token": token},
            )
        if response.status_code == 401:
            raise HTTPException(401, "会话已失效，请重新登录")
        response.raise_for_status()
        data = response.json().get("data", {})
        if data.get("sessions_enabled") is not True:
            raise ValueError("Common session enforcement is disabled")
        if (
            str(data.get("user_id")) != str(payload.get("sub"))
            or data.get("session_id") != payload["sid"]
            or data.get("version") != payload["sv"]
        ):
            raise HTTPException(401, "会话信息不一致")
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(503, "暂时无法验证会话，请稍后重试") from exc
