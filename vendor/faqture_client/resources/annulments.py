"""Comunicaciones de baja (RA) y resúmenes diarios (RC)."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from ..results import AnnulmentResult
from ..transport import HttpTransport

_ITEM_KEYS = {
    "external_id": "externalId",
    "document_id": "documentId",
    "reason": "reason",
    "confirm_not_granted": "confirmNotGranted",
}


def _item_to_api(item: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in item.items():
        out[_ITEM_KEYS.get(key, key)] = value
    if "externalId" not in out and "documentId" not in out:
        raise ValueError("Cada item de anulación requiere external_id o document_id")
    if not out.get("reason"):
        raise ValueError("Cada item de anulación requiere reason")
    return out


class AnnulmentsResource:
    def __init__(self, transport: HttpTransport) -> None:
        self._http = transport

    def create(
        self, items: Iterable[Mapping[str, Any]], reference_date: str | None = None
    ) -> AnnulmentResult:
        """Crea una RA o un RC según el tipo de los comprobantes (`POST /annulments`)."""
        payload: dict[str, Any] = {"items": [_item_to_api(i) for i in items]}
        if not payload["items"]:
            raise ValueError("Se requiere al menos un item")
        if reference_date:
            payload["referenceDate"] = reference_date
        return AnnulmentResult.from_body(self._http.request("POST", "/annulments", json=payload))

    def direct(self, document_id: int, reason: str) -> AnnulmentResult:
        """Anula una boleta no otorgada (`POST /annulments/direct`). Es idempotente en Faqture."""
        payload = {"documentId": int(document_id), "reason": reason, "confirmNotGranted": True}
        return AnnulmentResult.from_body(
            self._http.request("POST", "/annulments/direct", json=payload)
        )

    def submit(self, annulment_id: int) -> AnnulmentResult:
        return AnnulmentResult.from_body(
            self._http.request("POST", f"/annulments/{int(annulment_id)}/submit")
        )

    def status(self, annulment_id: int) -> AnnulmentResult:
        """Consulta el ticket en SUNAT (`POST /annulments/{id}/status`)."""
        return AnnulmentResult.from_body(
            self._http.request("POST", f"/annulments/{int(annulment_id)}/status")
        )

    def get(self, id_or_external_id: int | str) -> AnnulmentResult:
        return AnnulmentResult.from_body(
            self._http.request("GET", f"/annulments/{id_or_external_id}")
        )
