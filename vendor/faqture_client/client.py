"""Punto de entrada del SDK."""

from __future__ import annotations

from typing import Callable

import requests

from .auth import StaticTokenProvider, TokenProvider
from .resources import AnnulmentsResource, DispatchesResource, DocumentsResource, DownloadsResource
from .transport import HttpTransport


class FaqtureClient:
    """Cliente de la API de integradores de Faqture para un tenant.

    `base_url` incluye `/api`, por ejemplo `https://miempresa.faqture.com/api`.
    `token` es un `stk_...` (plan INTERNAL) o cualquier `TokenProvider`.
    """

    def __init__(
        self,
        base_url: str,
        token: str | TokenProvider,
        *,
        timeout: float = 30.0,
        max_get_retries: int = 3,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        provider = StaticTokenProvider(token) if isinstance(token, str) else token
        kwargs = {"sleep": sleep} if sleep is not None else {}
        self._transport = HttpTransport(
            base_url,
            provider,
            timeout=timeout,
            max_get_retries=max_get_retries,
            session=session,
            **kwargs,
        )
        self.documents = DocumentsResource(self._transport)
        self.dispatches = DispatchesResource(self._transport)
        self.annulments = AnnulmentsResource(self._transport)
        self.downloads = DownloadsResource(self._transport)

    @property
    def base_url(self) -> str:
        return self._transport.base_url

    def __repr__(self) -> str:
        return f"FaqtureClient(base_url={self.base_url!r})"
