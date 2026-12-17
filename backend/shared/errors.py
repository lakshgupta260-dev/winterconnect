"""Typed application errors mapped to consistent HTTP status codes."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base error for all WinterConnect backend domain and API failures."""

    status_code: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ValidationError(AppError):
    status_code = 400
    code = "VALIDATION_ERROR"


class AuthenticationError(AppError):
    status_code = 401
    code = "AUTHENTICATION_REQUIRED"


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"


class IdempotencyReplay(Exception):
    """Raised internally when an operation_id was already committed."""

    def __init__(self, snapshot: dict[str, Any]) -> None:
        super().__init__("Idempotent replay")
        self.snapshot = snapshot


class ExternalServiceError(AppError):
    status_code = 502
    code = "EXTERNAL_SERVICE_ERROR"
