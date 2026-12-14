"""Anulaciones: ventas marcadas como ANULADO en el POS que ya fueron enviadas."""

from base.comercial.db import get_connection
from dominio import Comprobante, TipoComprobante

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
