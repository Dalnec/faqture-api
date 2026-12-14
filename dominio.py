"""Tipos compartidos entre lectores (models), emisores (envio) y la base de datos."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TipoComprobante(str, Enum):
    DOCUMENTO = 'DOCUMENTO'          # facturas (01) y boletas (03)
    NOTA_VENTA = 'NOTA_VENTA'        # notas de venta (80), no son comprobantes SUNAT
    NOTA_CREDITO = 'NOTA_CREDITO'    # notas de crédito (07)
    GUIA = 'GUIA'                    # guías de remisión (09)
    ANULACION = 'ANULACION'          # baja / resumen de un documento ya enviado


@dataclass
class Comprobante:
    """Un registro de la BD listo para enviar.

    `id_origen` es la PK de la tabla de origen (id_venta, id_notas_credito_debito o id_guia).
    `payload` es el JSON del comprobante, sin campos internos.
    """
    tipo: TipoComprobante
    id_origen: int
    referencia: str
    payload: dict[str, Any] = field(default_factory=dict)


class EstadoEnvio(str, Enum):
    REGISTRADO = 'REGISTRADO'        # el API lo recibió (aceptado o pendiente en SUNAT)
    RECHAZADO = 'RECHAZADO'          # el API o SUNAT lo rechazó; se guarda el error
    NO_ENCONTRADO = 'NO_ENCONTRADO'  # (anulaciones) el documento a anular no existe en el API
    REINTENTAR = 'REINTENTAR'        # red o credenciales: se deja como está para el próximo ciclo


class CategoriaError(str, Enum):
    """Categorías que entiende el backend central de monitoreo."""
    CREDENCIAL = 'credential'
    RECHAZO = 'rejection'
    CONEXION = 'connection'


@dataclass
class ResultadoEnvio:
    estado: EstadoEnvio
    observacion: str = ''
    external_id: str | None = None
    error: str | None = None
    categoria_error: CategoriaError | None = None

    @classmethod
    def reintentar(cls, categoria: CategoriaError, error: str) -> 'ResultadoEnvio':
        return cls(EstadoEnvio.REINTENTAR, error=error, categoria_error=categoria)
