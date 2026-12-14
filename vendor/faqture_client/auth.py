"""Proveedores de token.

`TokenProvider` es el punto de extensión: hoy se usa el token estático de los
clientes INTERNAL (`stk_...`); un proveedor por client credentials puede
agregarse sin tocar el cliente.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class TokenProvider(Protocol):
    def get_token(self) -> str:
        """Devuelve el token vigente para el header `Authorization: Bearer`."""
        ...

    def invalidate(self) -> None:
        """Descarta el token en caché después de un 401."""
        ...


class StaticTokenProvider:
    """Token persistente de un cliente de integración con plan INTERNAL."""

    def __init__(self, token: str) -> None:
        if not token or not token.strip():
            raise ValueError("El token de Faqture es obligatorio")
        self._token = token.strip()

    def get_token(self) -> str:
        return self._token

    def invalidate(self) -> None:
        # Un token estático no se renueva: si fue revocado, el reintento vuelve a fallar.
        return None

    def __repr__(self) -> str:
        return "StaticTokenProvider(token=***)"
