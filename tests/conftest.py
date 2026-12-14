import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

# Raíz del repo en el path para importar los módulos del proyecto
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dominio import Comprobante, TipoComprobante  # noqa: E402

FIXTURES = Path(__file__).parent / 'fixtures'


def respuesta_faqture(nombre: str) -> dict[str, Any]:
    """Respuesta real de Faqture (copiada de faqture-client/contract/responses)."""
    return json.loads((FIXTURES / 'faqture' / nombre).read_text(encoding='utf-8'))


class FakeResponse:
    def __init__(self, status: int, body: Any = None, text: str | None = None):
        self.status_code = status
        self._body = body
        self.text = text if text is not None else json.dumps(body)

    def json(self) -> Any:
        if self._body is None:
            raise ValueError('not json')
        return self._body


class FakeSession:
    """Sesión HTTP falsa: devuelve las respuestas en orden y registra cada request."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs):
        self.llamadas.append({'method': method, 'url': url, **kwargs})
        if not self.respuestas:
            raise AssertionError(f'Request inesperado: {method} {url}')
        item = self.respuestas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def factura() -> Comprobante:
    return Comprobante(
        tipo=TipoComprobante.DOCUMENTO,
        id_origen=10,
        referencia='F001-100',
        payload={'serie_documento': 'F001', 'numero_documento': 100, 'codigo_tipo_documento': '01'},
    )
