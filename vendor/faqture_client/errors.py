"""Jerarquía de errores del SDK.

Cada error conserva el código HTTP y el cuerpo devuelto por Faqture para que el
integrador pueda registrar el detalle sin volver a pedirlo.
"""

from __future__ import annotations

from typing import Any


class FaqtureError(Exception):
    """Error base de todas las fallas del SDK."""

    def __init__(self, message: str, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.body = body


class AuthenticationError(FaqtureError):
    """401: token ausente, vencido o revocado (tras un reintento con token invalidado)."""


class PermissionDeniedError(FaqtureError):
    """403: falta un scope, la IP no está permitida o el tenant no corresponde. No se reintenta."""


class ValidationError(FaqtureError):
    """400 con `message` en forma de lista: el payload no pasó la validación."""

    def __init__(self, errors: list[str], status_code: int | None = 400, body: Any = None) -> None:
        super().__init__("; ".join(errors), status_code, body)
        self.errors = errors


class BusinessRuleError(FaqtureError):
    """400/409/422 con `message` en texto: una regla de negocio rechazó la operación."""


class NotFoundError(FaqtureError):
    """404: el recurso (documento, anulación o tenant) no existe."""


class TransportError(FaqtureError):
    """Fallo de red o 5xx en una lectura, después de agotar los reintentos."""


class AmbiguousTransportError(TransportError):
    """Timeout, conexión cortada o 5xx en un POST: el documento PUDO haberse creado.

    No reenvíes a ciegas: consulta el estado por serie y número (ver `issue_safely`).
    """


class UnexpectedResponseError(FaqtureError):
    """La respuesta no es JSON o no tiene la forma esperada."""
