"""Notas de crédito: lectura desde comercial.notas_credito_debito y armado del JSON."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from base.comercial.db import get_connection
from dominio import Comprobante, TipoComprobante

CODIGO_NOTA_CREDITO = '07'

SQL_CABECERA = """
    SELECT N.id_notas_credito_debito, N.serie, N.numero, N.fecha, N.codigo_motivo,
        N.motivo, V.observaciones_declaracion as observaciones_declaracion_venta,
        CASE WHEN C.dni != '' THEN C.dni WHEN C.ruc != '' THEN C.ruc ELSE '00000000' END cliente_numero_de_documento,
        N.persona, N.direccion, N.id_puntodeventa, TD.codigo_sunat,
        CASE WHEN C.ruc != '' THEN '6' WHEN C.dni != '' THEN '1' ELSE '0' END cliente_tipo_de_documento,
        V.num_serie, V.num_documento
    FROM comercial.notas_credito_debito N,
        comercial.ventas V,
        comercial.cliente C,
        comercial.tipodocumento TD
    WHERE N.id_referencia = V.id_venta
        AND N.estado_declaracion = 'PENDIENTE'
        AND N.observaciones_declaracion = ''
        AND C.codigo_cliente = V.codigo_cliente
        AND TD.id_tipodocumento = V.id_tipodocumento
    ORDER BY N.id_notas_credito_debito
"""

SQL_DETALLE = """
    SELECT D.codigo_producto, D.descripcion, D.cantidad, D.precio_unitario
    FROM comercial.detalle_notas_credito_debito AS D
    WHERE id_notas_credito_debito = %s
"""


@dataclass
class DetalleNotaCredito:
    codigo_producto: str
    nombre_producto: str
    cantidad: float
    precio_producto: float
    importe: float = field(init=False)

    def __post_init__(self):
        # El importe se calcula antes de pasar a float (Decimal exacto desde PostgreSQL).
        self.importe = float(self.cantidad * self.precio_producto)
        self.cantidad = float(self.cantidad)
        self.precio_producto = float(self.precio_producto)


@dataclass
class NotaCredito:
    id_nota: int
    serie_documento: str
    numero_documento: int
    fecha: datetime
    codigo_tipo_nota: str
    motivo: str
    documento_cliente: str
    nombre_cliente: str
    direccion_cliente: str
    punto_venta: str
    codigo_tipo_documento_afectado: str
    codigo_tipo_documento_identidad: str
    serie_afectada: str
    numero_afectado: int
    detalle: list[DetalleNotaCredito] = field(default_factory=list)

    @property
    def referencia(self) -> str:
        return f'{self.serie_documento}-{self.numero_documento}'

    @property
    def total(self) -> float:
        # Suma acumulada simple (no sum(): desde Python 3.12 usa suma compensada y cambia decimales).
        total = 0.0
        for detalle in self.detalle:
            total += detalle.importe
        return total


def leer_notas_credito() -> list[Comprobante]:
    return [
        Comprobante(
            tipo=TipoComprobante.NOTA_CREDITO,
            id_origen=int(nota.id_nota),
            referencia=nota.referencia,
            payload=construir_payload(nota),
        )
        for nota in consultar_notas_credito()
    ]


def consultar_notas_credito(sql_cabecera: str = SQL_CABECERA) -> list[NotaCredito]:
    notas = []
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(sql_cabecera)
            for fila in cursor.fetchall():
                nota = _nota_desde_fila(fila)
                cursor.execute(SQL_DETALLE, (nota.id_nota,))
                nota.detalle = [DetalleNotaCredito(*fila_detalle) for fila_detalle in cursor.fetchall()]
                notas.append(nota)
    return notas


def _nota_desde_fila(fila) -> NotaCredito:
    return NotaCredito(
        id_nota=fila[0],
        serie_documento=fila[1],
        numero_documento=fila[2],
        fecha=fila[3],
        codigo_tipo_nota=fila[4],
        motivo=fila[5],
        # fila[6]: observaciones de la venta (no se usa en el payload)
        documento_cliente=fila[7],
        nombre_cliente=fila[8],
        direccion_cliente=fila[9] or '',
        punto_venta=fila[10],
        codigo_tipo_documento_afectado=fila[11],
        codigo_tipo_documento_identidad=fila[12],
        serie_afectada=fila[13],
        numero_afectado=fila[14],
    )


def construir_payload(nota: NotaCredito) -> dict[str, Any]:
    """Nota de crédito exonerada (20), con el total igual a la suma del detalle."""
    total = nota.total
    return {
        'informacion_adicional': f'Forma de pago:|Caja: {nota.punto_venta}',
        'serie_documento': nota.serie_documento,
        'numero_documento': int(nota.numero_documento),
        'fecha_de_emision': nota.fecha.strftime('%Y-%m-%d'),
        'hora_de_emision': nota.fecha.strftime('%H:%M:%S'),
        'codigo_tipo_documento': CODIGO_NOTA_CREDITO,
        'codigo_tipo_nota': nota.codigo_tipo_nota,
        'motivo_o_sustento_de_nota': nota.motivo,
        'codigo_tipo_moneda': 'PEN',
        'numero_orden_de_compra': '',
        'documento_afectado': {
            'serie_documento': nota.serie_afectada,
            'numero_documento': int(nota.numero_afectado),
            'codigo_tipo_documento': nota.codigo_tipo_documento_afectado,
        },
        'totales': {
            'total_exportacion': 0,
            'total_operaciones_gravadas': 0,
            'total_operaciones_inafectas': 0,
            'total_operaciones_exoneradas': total,
            'total_operaciones_gratuitas': 0,
            'total_igv': 0,
            'total_impuestos': 0,
            'total_valor': total,
            'total_venta': total,
        },
        'datos_del_cliente_o_receptor': {
            'codigo_tipo_documento_identidad': nota.codigo_tipo_documento_identidad,
            'numero_documento': nota.documento_cliente,
            'apellidos_y_nombres_o_razon_social': nota.nombre_cliente,
            'codigo_pais': 'PE',
            'ubigeo': '',
            'direccion': nota.direccion_cliente,
            'correo_electronico': '',
            'telefono': '',
        },
        'items': [_item(d) for d in nota.detalle],
    }


def _item(detalle: DetalleNotaCredito) -> dict[str, Any]:
    total = round(detalle.cantidad * detalle.precio_producto, 3)
    return {
        'codigo_interno': detalle.codigo_producto,
        'descripcion': detalle.nombre_producto,
        'codigo_producto_sunat': '',
        'unidad_de_medida': 'NIU',
        'cantidad': detalle.cantidad,
        'valor_unitario': detalle.precio_producto,
        'codigo_tipo_precio': '01',
        'precio_unitario': detalle.precio_producto,
        'codigo_tipo_afectacion_igv': '20',
        'total_base_igv': total,
        'porcentaje_igv': 18,
        'total_igv': 0,
        'total_impuestos': 0,
        'total_valor_item': total,
        'total_item': total,
    }
