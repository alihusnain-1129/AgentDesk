"""Error codes shared by the REST API and the MCP tools (L1SPEC 8.5)."""

HTTP_STATUS = {
    "VALIDATION_ERROR": 400, "UNAUTHENTICATED": 401, "FORBIDDEN": 403, "NOT_FOUND": 404,
    "OFFERING_NOT_FOUND": 404, "BOOKING_NOT_FOUND": 404, "CONFLICT": 409, "NO_AVAILABILITY": 409,
    "PRICE_CHANGED": 409, "INVALID_DATES": 422, "CAPACITY_EXCEEDED": 422,
    "CONFIRMATION_REQUIRED": 422, "CANCELLATION_NOT_ALLOWED": 422, "URL_NOT_ALLOWED": 422,
    "RATE_LIMITED": 429, "INTERNAL_ERROR": 500, "TEMPORARILY_UNAVAILABLE": 503,
}
RETRYABLE = {"RATE_LIMITED", "TEMPORARILY_UNAVAILABLE"}


class AppError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE

    @property
    def http_status(self) -> int:
        return HTTP_STATUS.get(self.code, 500)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": self.retryable, "details": self.details}
