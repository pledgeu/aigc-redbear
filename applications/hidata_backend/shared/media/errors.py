class MediaProcessingError(ValueError):
    """Pure media validation failure, independent of any service runtime."""

    def __init__(self, message: str, status_code: int = 422, code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code if code is not None else status_code
