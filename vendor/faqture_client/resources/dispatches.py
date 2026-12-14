"""Guías de remisión electrónicas (09 remitente, 31 transportista)."""

from __future__ import annotations

from typing import Any, Mapping

from ..results import IssueResult
from ..transport import HttpTransport


class DispatchesResource:
    def __init__(self, transport: HttpTransport) -> None:
        self._http = transport

    def issue(self, payload: Mapping[str, Any]) -> IssueResult:
        """Registra (y según el modo de envío, envía) una guía (`POST /dispatches`)."""
        return IssueResult.from_envelope(self._http.request("POST", "/dispatches", json=payload))

    def send(self, external_id: str) -> IssueResult:
        """Envía a SUNAT una guía registrada (`POST /dispatches/send`)."""
        body = self._http.request("POST", "/dispatches/send", json={"external_id": external_id})
        return IssueResult.from_envelope(body)

    def status_ticket(
        self,
        *,
        external_id: str | None = None,
        serie: str | None = None,
        number: int | str | None = None,
    ) -> IssueResult:
        """Consulta el ticket de SUNAT de una guía (`POST /dispatches/status_ticket`)."""
        if not external_id and not (serie and number is not None):
            raise ValueError("Indique external_id, o serie y number")
        payload = {"external_id": external_id} if external_id else {"serie": serie, "number": number}
        return IssueResult.from_envelope(
            self._http.request("POST", "/dispatches/status_ticket", json=payload)
        )
