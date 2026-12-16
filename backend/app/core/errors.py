"""Domain errors. Services raise these; the API layer maps them to HTTP responses."""


class DomainError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(DomainError):
    status_code = 404
    code = "not_found"


class Forbidden(DomainError):
    status_code = 403
    code = "forbidden"


class Unauthorized(DomainError):
    status_code = 401
    code = "unauthorized"


class Conflict(DomainError):
    status_code = 409
    code = "conflict"


class LimitExceeded(DomainError):
    status_code = 429
    code = "limit_exceeded"


class ServiceUnavailable(DomainError):
    status_code = 503
    code = "service_unavailable"
