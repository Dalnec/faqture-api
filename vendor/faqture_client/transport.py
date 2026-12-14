"""Transporte HTTP: autenticación, reintentos seguros y traducción de errores."""

from __future__ import annotations

import time
from typing import Any, Callable, Mapping

import requests

from .auth import TokenProvider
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

USER_AGENT = "faqture-client-python/0.1.0"


class HttpTransport:
    """Envía requests a la API de Faqture.

    - Solo las lecturas (GET) se reintentan ante fallas de red o 5xx.
    - Un POST que falla sin respuesta clara lanza `AmbiguousTransportError`.
    - Un 401 invalida el token y repite la petición una sola vez.
    """

    def __init__(
        self,
        base_url: str,
        token_provider: TokenProvider,
        *,
        timeout: float = 30.0,
        max_get_retries: int = 3,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not base_url or not base_url.strip():
            raise ValueError("base_url es obligatorio")
        self.base_url = base_url.strip().rstrip("/")
        self._tokens = token_provider
        self._timeout = timeout
        self._max_get_retries = max(0, max_get_retries)
        self._session = session or requests.Session()
        self._sleep = sleep

    def url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        method = method.upper()
        response = self._send_with_auth(method, path, json=json, params=params)
        return self._parse(response, method)

    def _send_with_auth(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        response = self._send_with_retries(method, path, **kwargs)
        if response.status_code == 401:
            self._tokens.invalidate()
            response = self._send_with_retries(method, path, **kwargs)
        return response

    def _send_with_retries(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        retries = self._max_get_retries if method == "GET" else 0
        attempt = 0
        while True:
            try:
                response = self._send_once(method, path, **kwargs)
            except requests.RequestException as exc:
                if attempt < retries:
                    self._backoff(attempt)
                    attempt += 1
                    continue
                if method == "GET":
                    raise TransportError(f"Error de red en {method} {path}: {exc}") from exc
                raise AmbiguousTransportError(
                    f"Sin respuesta clara en {method} {path}: {exc}. Consulta el estado antes de reintentar."
                ) from exc

            if response.status_code >= 500 and attempt < retries:
                self._backoff(attempt)
                attempt += 1
                continue
            return response

    def _send_once(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        headers = {
            "Authorization": f"Bearer {self._tokens.get_token()}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        params = {k: v for k, v in (kwargs.get("params") or {}).items() if v is not None}
        return self._session.request(
            method,
            self.url(path),
            json=kwargs.get("json"),
            params=params or None,
            headers=headers,
            timeout=self._timeout,
        )

    def _backoff(self, attempt: int) -> None:
        self._sleep(min(2**attempt, 8))

    def _parse(self, response: requests.Response, method: str) -> Any:
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None

        if 200 <= status < 300:
            if body is None:
                raise UnexpectedResponseError(
                    f"Respuesta no JSON ({status})", status, response.text[:500]
                )
            return body

        message = _message(body, response)
        if status == 400 and isinstance(body, dict) and isinstance(body.get("message"), list):
            raise ValidationError([str(m) for m in body["message"]], status, body)
        if status in (400, 409, 422):
            raise BusinessRuleError(message, status, body)
        if status == 401:
            raise AuthenticationError(message, status, body)
        if status == 403:
            raise PermissionDeniedError(message, status, body)
        if status == 404:
            raise NotFoundError(message, status, body)
        if status >= 500:
            error_cls = TransportError if method == "GET" else AmbiguousTransportError
            raise error_cls(message, status, body)
        raise FaqtureError(message, status, body)

    def __repr__(self) -> str:
        return f"HttpTransport(base_url={self.base_url!r})"


def _message(body: Any, response: requests.Response) -> str:
    if isinstance(body, dict):
        msg = body.get("message") or body.get("error")
        if isinstance(msg, list):
            return "; ".join(str(m) for m in msg)
        if msg:
            return str(msg)
    return f"HTTP {response.status_code}: {response.text[:200]}"
