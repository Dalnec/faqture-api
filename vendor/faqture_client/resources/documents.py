"""Comprobantes de pago electrónicos (01, 03, 04, 07, 08)."""

from __future__ import annotations

from typing import Any, Mapping

from ..errors import AmbiguousTransportError, NotFoundError
from ..results import IssueResult, Outcome
from ..transport import HttpTransport


class DocumentsResource:
    def __init__(self, transport: HttpTransport) -> None:
        self._http = transport

    def issue(self, payload: Mapping[str, Any]) -> IssueResult:
        """Emite un comprobante (`POST /documents`). No reintenta."""
        return IssueResult.from_envelope(self._http.request("POST", "/documents", json=payload))

    def issue_safely(self, payload: Mapping[str, Any]) -> IssueResult:
        """Emite y, si la respuesta fue ambigua, reconcilia por serie y número antes de reintentar.

        Faqture no tiene clave de idempotencia: la serie y el número identifican el comprobante.
        """
        serie = payload.get("serie_documento")
        number = payload.get("numero_documento")
        if number in (None, "", "#") or not serie:
            raise ValueError(
                "issue_safely requiere serie_documento y numero_documento explícitos (no '#')"
            )
        try:
            return self.issue(payload)
        except AmbiguousTransportError:
            pass

        try:
            current = self.status(
                serie=str(serie),
                number=number,
                document_type=payload.get("codigo_tipo_documento"),
            )
        except NotFoundError:
            return self.issue(payload)

        if current.outcome is Outcome.EXCEPTION and current.id is not None:
            self.resend(current.id)
            return self.status(external_id=current.external_id) if current.external_id else current
        return current

    def status(
        self,
        *,
        external_id: str | None = None,
        serie: str | None = None,
        number: int | str | None = None,
        document_type: str | None = None,
    ) -> IssueResult:
        """Estado guardado en Faqture (`GET /documents/status`), por external_id o por serie y número."""
        if external_id and serie:
            raise ValueError("Use external_id o serie y number, no ambos")
        if not external_id and not (serie and number is not None):
            raise ValueError("Indique external_id, o serie y number")
        params = (
            {"external_id": external_id}
            if external_id
            else {"serie": serie, "number": number, "document_type": document_type}
        )
        return IssueResult.from_envelope(self._http.request("GET", "/documents/status", params=params))

    def resend(self, document_id: int) -> dict[str, Any]:
        """Reenvía a SUNAT un documento pendiente o en excepción (scope documents:admin)."""
        return self._http.request("POST", f"/documents/{int(document_id)}/resend")

    def submit(self, document_id: int) -> dict[str, Any]:
        """Firma si hace falta y envía (scope documents:admin)."""
        return self._http.request("POST", f"/documents/{int(document_id)}/submit")
