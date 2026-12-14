"""Cliente oficial de la API de integradores de Faqture."""

from .auth import StaticTokenProvider, TokenProvider
from .client import FaqtureClient
from .errors import (
    AmbiguousTransportError,
    AuthenticationError,
    BusinessRuleError,
    FaqtureError,
    NotFoundError,
    PermissionDeniedError,
    TransportError,
    UnexpectedResponseError,
    ValidationError,
)
from .results import AnnulmentResult, IssueResult, Links, Outcome

__version__ = "0.1.0"

__all__ = [
    "AmbiguousTransportError",
    "AnnulmentResult",
    "AuthenticationError",
    "BusinessRuleError",
    "FaqtureClient",
    "FaqtureError",
    "IssueResult",
    "Links",
    "NotFoundError",
    "Outcome",
    "PermissionDeniedError",
    "StaticTokenProvider",
    "TokenProvider",
    "TransportError",
    "UnexpectedResponseError",
    "ValidationError",
]
