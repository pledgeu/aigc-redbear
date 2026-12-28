class PaymentClientError(Exception):
    """
    Unified payment client error used by payment gateways and the registry.
    """

    def __init__(
        self, message: str, error_code: str = "PAYMENT_ERROR", status_code: int = 502
    ):
        super().__init__(message)

        self.message = message
        self.error_code = error_code
        self.status_code = status_code
