class HiDataError(Exception):
    """Base class for SDK failures."""


class ApiError(HiDataError):
    def __init__(self, status_code, code, message, *, request_id=None, retry_after=None, retryable=False):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.request_id = request_id
        self.retry_after = retry_after
        self.retryable = retryable
        self.idempotency_key = None


class TransportError(HiDataError):
    def __init__(self, *, idempotency_key=None):
        super().__init__("API connection failed")
        self.idempotency_key = idempotency_key


class ProtocolError(HiDataError):
    """The response is incomplete or does not match the public protocol."""


class GenerationError(HiDataError):
    def __init__(self, task):
        super().__init__(f"Generation {task['task_id']} {task['status']}")
        self.task = task


class WaitTimeout(HiDataError, TimeoutError):
    """The local polling or download deadline expired. The generation can still be queried."""


class WebhookVerificationError(HiDataError):
    """The signed delivery could not be authenticated."""
