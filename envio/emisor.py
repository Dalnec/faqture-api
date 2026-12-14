"""Contrato común de los emisores y fábrica según [API] PROVIDER."""

from typing import Protocol

from config import PROVEEDOR_FAQTURE, PROVEEDOR_LEGACY
from dominio import Comprobante, ResultadoEnvio, TipoComprobante


class Emisor(Protocol):
    """Envía un comprobante a un API de facturación y traduce la respuesta a ResultadoEnvio.

    Un emisor nunca escribe en la BD ni reporta errores: eso lo hace el Procesador.
    """

    nombre: str

    def soporta(self, tipo: TipoComprobante) -> bool: ...

    def enviar(self, comprobante: Comprobante) -> ResultadoEnvio: ...


def crear_emisor(proveedor: str, url: str, token: str, ssl_verify: bool = False) -> Emisor:
    if proveedor == PROVEEDOR_FAQTURE:
        from envio.faqture import EmisorFaqture
        return EmisorFaqture(url, token)
    if proveedor == PROVEEDOR_LEGACY:
        from envio.legacy import EmisorLegacy
        return EmisorLegacy(url, token, ssl_verify=ssl_verify)
    raise ValueError(f'Proveedor desconocido: {proveedor}')
