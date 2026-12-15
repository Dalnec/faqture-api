"""Tipos compartidos entre lectores (models), emisores (envio) y la base de datos."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class TipoComprobante(str, Enum):
    DOCUMENTO = 'DOCUMENTO'          # facturas (01) y boletas (03)
    NOTA_VENTA = 'NOTA_VENTA'        # notas de venta (80), no son comprobantes SUNAT
    NOTA_CREDITO = 'NOTA_CREDITO'    # notas de crédito (07)
    GUIA = 'GUIA'                    # guías de remisión (09)
    ANULACION = 'ANULACION'          # baja / resumen de un documento ya enviado
    CONSULTA_ANULACION = 'CONSULTA_ANULACION'  # respuesta de SUNAT a una baja ya enviada (ticket)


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
    EN_ESPERA = 'EN_ESPERA'          # (anulaciones) el proveedor recibió la baja; falta la respuesta de SUNAT
    SIN_RESPUESTA = 'SIN_RESPUESTA'  # (anulaciones) SUNAT no respondió el ticket dentro del plazo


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
    def reintentar(cls, categoria: CategoriaError | None, error: str) -> 'ResultadoEnvio':
        return cls(EstadoEnvio.REINTENTAR, error=error, categoria_error=categoria)


FORMATO_FECHA_BAJA = '%Y-%m-%d %H:%M'


@dataclass
class SeguimientoBaja:
    """Lo que se guarda de una baja en `observaciones_declaracion` para consultarla después.

    `comercial.ventas` no tiene columnas para el ID de la baja ni para la hora de envío; este
    texto corto las lleva: `baja:41;enviada:2026-12-14 19:53;archivo:…;ticket:…;SUNAT:PENDIENTE`.
    """
    id_baja: int | None
    enviada: datetime
    archivo: str = ''
    ticket: str = ''
    sunat: str = ''
    detalle: str = ''

    def a_texto(self) -> str:
        partes = [f'baja:{self.id_baja or ""}', f'enviada:{self.enviada.strftime(FORMATO_FECHA_BAJA)}']
        partes += [f'{clave}:{valor}' for clave, valor in
                   (('archivo', self.archivo), ('ticket', self.ticket), ('SUNAT', self.sunat)) if valor]
        if self.detalle:
            partes.append(self.detalle)
        return ';'.join(partes)

    @staticmethod
    def id_desde_texto(texto: str | None) -> int | None:
        coincidencia = re.search(r'\bbaja:(\d+)', texto or '')
        return int(coincidencia.group(1)) if coincidencia else None

    @staticmethod
    def enviada_desde_texto(texto: str | None) -> datetime | None:
        coincidencia = re.search(r'\benviada:(\d{4}-\d{2}-\d{2} \d{2}:\d{2})', texto or '')
        return datetime.strptime(coincidencia.group(1), FORMATO_FECHA_BAJA) if coincidencia else None
