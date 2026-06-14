from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("python-posthorn")
except PackageNotFoundError:
    __version__ = "0.0.0"

from .client import PosthornClient
from .exceptions import (
    PosthornAPIError,
    PosthornAuthError,
    PosthornConflictError,
    PosthornHTTPError,
    PosthornRateLimitError,
    PosthornResponseError,
    PosthornTransportError,
    PosthornValidationError,
)
from .models import DryRunResponse, PreparedMessage, SuccessResponse, ValidationErrorBody

__all__ = [
    "__version__",
    "DryRunResponse",
    "PosthornAPIError",
    "PosthornAuthError",
    "PosthornClient",
    "PosthornConflictError",
    "PosthornHTTPError",
    "PosthornRateLimitError",
    "PosthornResponseError",
    "PosthornTransportError",
    "PosthornValidationError",
    "PreparedMessage",
    "SuccessResponse",
    "ValidationErrorBody",
]
