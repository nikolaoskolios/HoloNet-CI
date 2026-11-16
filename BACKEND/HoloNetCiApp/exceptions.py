"""Domain errors raised by the service layer.

Services know nothing about HTTP; main.py maps these to JSON responses, so the
same services can be reused from scripts (e.g. seed_admin) without FastAPI.
"""


class DomainError(Exception):
    status_code = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class BadRequestError(DomainError):
    status_code = 400


class UnauthorizedError(DomainError):
    status_code = 401


class ForbiddenError(DomainError):
    status_code = 403


class NotFoundError(DomainError):
    status_code = 404


class ConflictError(DomainError):
    # 400 rather than 409 to keep the API contract the clients already rely on.
    status_code = 400


class UnprocessableError(DomainError):
    status_code = 422
