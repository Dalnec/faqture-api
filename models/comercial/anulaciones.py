"""Anulaciones: ventas marcadas como ANULADO en el POS que ya fueron enviadas."""

from base.comercial.db import ESTADO_ENVIADO, get_connection
from dominio import Comprobante, SeguimientoBaja, TipoComprobante
from logger import get_logger

log = get_logger()

MOTIVO_POR_DEFECTO = 'ANULACION DE LA OPERACION'

SQL_ANULACIONES = """
    SELECT
        V.id_venta,
        V.fecha_hora,
        TD.codigo_sunat,
        V.motivo_anulacion,
        V.external_id,
        V.num_serie,
        V.num_documento
    FROM comercial.ventas V
        INNER JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
    WHERE V.estado_declaracion_anulado = 'PENDIENTE'
        AND V.codigo_cliente = 'ANULADO'
        AND V.estado_declaracion = 'PROCESADO'
        AND TD.codigo_sunat IN ('01', '03')
    ORDER BY V.fecha_hora
"""


def leer_anulaciones() -> list[Comprobante]:
    """El payload lleva lo necesario para pedir la baja; cada emisor lo traduce a su API."""
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(SQL_ANULACIONES)
            filas = cursor.fetchall()

    return [
        Comprobante(
            tipo=TipoComprobante.ANULACION,
            id_origen=int(id_venta),
            referencia=f'{serie}-{numero}',
            payload={
                'external_id': external_id,
                'motivo': (motivo or '').strip() or MOTIVO_POR_DEFECTO,
                'fecha_de_emision': fecha.strftime('%Y-%m-%d'),
                'codigo_tipo_documento': codigo_sunat,
            },
        )
        for id_venta, fecha, codigo_sunat, motivo, external_id, serie, numero in filas
    ]


SQL_BAJAS_EN_ESPERA = """
    SELECT V.id_venta, V.num_serie, V.num_documento, V.observaciones_declaracion
    FROM comercial.ventas V
    WHERE V.estado_declaracion_anulado = %s
    ORDER BY V.fecha_hora
"""


def leer_bajas_en_espera() -> list[Comprobante]:
    """Bajas enviadas que esperan la respuesta de SUNAT. El ID de la baja va en la observación."""
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(SQL_BAJAS_EN_ESPERA, (ESTADO_ENVIADO,))
            filas = cursor.fetchall()
    return [c for c in (_consulta_de_baja(*fila) for fila in filas) if c is not None]


def _consulta_de_baja(id_venta, serie, numero, observacion) -> Comprobante | None:
    referencia = f'{serie}-{numero}'
    id_baja = SeguimientoBaja.id_desde_texto(observacion)
    if id_baja is None:
        log.warning(f'[CONSULTA_BAJA] id={id_venta} {referencia}: la observación no tiene "baja:<id>"; '
                    'se omite (corrígela o vuelve a pedir la baja desde el dashboard)')
        return None
    return Comprobante(
        tipo=TipoComprobante.CONSULTA_ANULACION,
        id_origen=int(id_venta),
        referencia=referencia,
        payload={'id_baja': id_baja, 'enviada': SeguimientoBaja.enviada_desde_texto(observacion)},
    )
