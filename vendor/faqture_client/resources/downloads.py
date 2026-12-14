"""URLs de descarga pública de comprobantes (el external_id actúa como secreto)."""

from __future__ import annotations

from urllib.parse import quote, urlencode

from ..transport import HttpTransport

_KINDS = {"xml", "pdf", "cdr"}


class DownloadsResource:
    def __init__(self, transport: HttpTransport) -> None:
        self._http = transport

    def document_url(self, kind: str, external_id: str, format: str | None = None) -> str:
        if kind not in _KINDS:
            raise ValueError(f"kind debe ser uno de {sorted(_KINDS)}")
        if not external_id:
            raise ValueError("external_id es obligatorio")
        url = self._http.url(f"/downloads/document/{kind}/{quote(external_id, safe='')}")
        if format and kind == "pdf":
            url = f"{url}?{urlencode({'format': format})}"
        return url
