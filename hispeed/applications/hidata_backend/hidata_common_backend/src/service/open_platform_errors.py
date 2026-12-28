"""Public error values shared by API, key, file and delivery services."""


class OpenError(Exception):
    retry_after: int

    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False, details: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.retryable = status, code, message, retryable
        self.details = details


def missing():
    return OpenError(404, "not_found", "资源不存在")
