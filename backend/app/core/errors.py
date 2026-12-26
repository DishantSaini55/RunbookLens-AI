"""Domain errors. Services raise these; one handler maps them to HTTP responses."""

from __future__ import annotations


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, **details: object) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class DuplicateDocumentError(ConflictError):
    code = "duplicate_document"


class ValidationFailedError(AppError):
    status_code = 422
    code = "validation_failed"


class UnsupportedFileError(AppError):
    status_code = 415
    code = "unsupported_file"


class FileTooLargeError(AppError):
    status_code = 413
    code = "file_too_large"


class CorruptDocumentError(AppError):
    status_code = 422
    code = "corrupt_document"


class StoppedError(AppError):
    """The user closed the stream before the answer was ready."""

    status_code = 499
    code = "stopped"


class LLMUnavailableError(AppError):
    """The configured model cannot be reached. Never replaced by a made-up answer."""

    status_code = 503
    code = "llm_unavailable"


class LLMTimeoutError(AppError):
    status_code = 504
    code = "llm_timeout"


class LLMResponseError(AppError):
    status_code = 502
    code = "llm_invalid_response"


class QueryTimeoutError(AppError):
    status_code = 504
    code = "query_timeout"


class ModelLoadError(AppError):
    status_code = 503
    code = "model_unavailable"
