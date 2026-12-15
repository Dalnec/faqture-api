"""Facturas, boletas y notas de venta: lectura desde comercial.ventas y armado del JSON."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from base.comercial.db import get_connection
from config import get_config
from dominio import Comprobante, TipoComprobante
from models.comercial.base_models import DetalleVenta, Venta

MONEDA = 'PEN'
DIAS_CREDITO = 30
CONDICION_CREDITO = 2
TASA_IGV = 1.18

SQL_CABECERA = """
    SELECT DISTINCT
        V.id_venta,
        V.num_serie,
        V.num_documento,
        V.fecha_hora,
        TD.codigo_sunat,
        CASE WHEN C.ruc != '' THEN '6' WHEN C.dni != '' THEN '1' ELSE '0' END cliente_tipo_de_documento,
        CASE WHEN C.dni != '' THEN C.dni WHEN C.ruc != '' THEN C.ruc ELSE '00000000' END cliente_numero_de_documento,
        C.nombres_cliente,
        D.direccion,
        (CASE WHEN (SELECT SUM(dv.monto_impuesto_bolsas) FROM comercial.detalle_venta dv WHERE dv.id_venta = V.id_venta AND dv.monto_impuesto_bolsas != 0) IS NULL THEN 0 ELSE (SELECT SUM(dv.monto_impuesto_bolsas) FROM comercial.detalle_venta dv WHERE dv.id_venta = V.id_venta AND dv.monto_impuesto_bolsas != 0) END) + V.monto_venta total,
        V.cod_empleado,
        MP.descripcion AS forma_pago,
        V.id_puntodeventa,
        V.descuento,
        V.igv,
        V.id_tipopago,
        V.numero_placa
    FROM comercial.ventas V
        INNER JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
        INNER JOIN comercial.cliente C ON C.codigo_cliente = V.codigo_cliente_anulado
        INNER JOIN comercial.direcciones D ON D.id_direcciones = V.id_direcciones
        INNER JOIN comercial.metodo_pago MP ON MP.id_metodo_pago = V.id_metodo_pago
    WHERE V.estado_declaracion = ANY(%s)
        -- ANULADO solo mientras la baja está pendiente: las ya anuladas (anulado = PROCESADO) no se reenvían
        AND (V.estado_declaracion <> 'ANULADO' OR V.estado_declaracion_anulado = 'PENDIENTE')
        AND V.num_serie NOT IN ('PRE')
        AND TD.codigo_sunat = ANY(%s)
        AND V.fecha_hora >= %s
    ORDER BY V.fecha_hora
"""

SQL_DETALLE = """
    SELECT
        P.codigo_producto codigo,
        DV.descripcion,
        DV.cantidad,
        DV.monto precio_unitario,
        CASE WHEN P.impuesto_bolsas = 'TRUE' THEN (SELECT parametros.valor::DECIMAL FROM comercial.parametros WHERE id_parametros = 72) * DV.cantidad ELSE 0 END impuesto_bolsas,
        DV.descuento_individual,
        porcentaje_descuento,
        (DV.cantidad * DV.monto) sub_total,
        monto_total,
        DV.igv,
        DV.igv_descuento,
        DV.descuento_total
    FROM comercial.detalle_venta DV
        INNER JOIN comercial.producto P ON P.codigo_producto = DV.codigo_producto
        INNER JOIN comercial.ventas V ON V.id_venta = DV.id_venta
    WHERE V.id_venta = %s
"""


@dataclass(frozen=True)
class OpcionesVenta:
    """Diferencias entre documentos SUNAT y notas de venta."""
    tipo: TipoComprobante
    estados: tuple[str, ...]
    codigos_sunat: tuple[str, ...]
    descuento_codigo: str
    descuento_descripcion: str
    redondear_cantidad: bool = False


DOCUMENTOS = OpcionesVenta(
    tipo=TipoComprobante.DOCUMENTO,
    estados=('PENDIENTE', 'ANULADO'),
    codigos_sunat=('01', '03'),
    descuento_codigo='01',
    descuento_descripcion='Descuentos que no afectan la base imponible del IGV/IVAP',
)

NOTAS_VENTA = OpcionesVenta(
    tipo=TipoComprobante.NOTA_VENTA,
    estados=('NO DECLARAR',),
    codigos_sunat=('80',),
    descuento_codigo='00',
    descuento_descripcion='Descuento Lineal',
    redondear_cantidad=True,
)


# --------------------------------------------------------------------------- lectura

def leer_documentos() -> list[Comprobante]:
    return leer_ventas(DOCUMENTOS)


def leer_notas_venta() -> list[Comprobante]:
    return leer_ventas(NOTAS_VENTA)


def leer_ventas(opciones: OpcionesVenta, desde: str | None = None) -> list[Comprobante]:
    desde = desde or get_config().date_header
    return [
        Comprobante(
            tipo=opciones.tipo,
            id_origen=int(venta.id_venta),
            referencia=venta.referencia,
            payload=construir_payload(venta, opciones),
        )
        for venta in consultar_ventas(opciones, desde)
    ]


def consultar_ventas(opciones: OpcionesVenta, desde: str) -> list[Venta]:
    ventas = []
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(SQL_CABECERA, (list(opciones.estados), list(opciones.codigos_sunat), desde))
            for fila in cursor.fetchall():
                venta = _venta_desde_fila(fila)
                cursor.execute(SQL_DETALLE, (venta.id_venta,))
                for fila_detalle in cursor.fetchall():
                    venta.agregar_detalle(_detalle_desde_fila(fila_detalle))
                ventas.append(venta)
    return ventas


def _venta_desde_fila(fila) -> Venta:
    return Venta(
        id_venta=fila[0],
        serie_documento=fila[1],
        numero_documento=fila[2],
        fecha_venta=fila[3],
        codigo_tipo_documento=fila[4],
        codigo_tipo_documento_identidad=fila[5],
        documento_cliente=fila[6],
        nombre_cliente=fila[7],
        direccion_cliente=fila[8] or '',
        total_venta=float(fila[9]),
        vendedor=fila[10],
        forma_pago=fila[11],
        punto_venta=fila[12],
        descuentos=float(fila[13]),
        igv=float(fila[14]),
        codigo_condicion_de_pago=fila[15],
        numero_placa=fila[16],
    )


def _detalle_desde_fila(fila) -> DetalleVenta:
    return DetalleVenta(
        codigo_producto=fila[0],
        nombre_producto=fila[1],
        cantidad=fila[2],
        precio_producto=fila[3],
        unidad_medida='UND',
        total_impuestos_bolsa_plastica=fila[4],
        desc_individual=fila[5],
        desc_porcentaje=fila[6],
        sub_total=fila[7],
        monto_total=fila[8],
        igv=fila[9],
        igv_descuento=fila[10],
        descuento_total=fila[11],
    )


# --------------------------------------------------------------------------- payload

def construir_payload(venta: Venta, opciones: OpcionesVenta) -> dict[str, Any]:
    """JSON del comprobante en el formato de la API (snake_case en español)."""
    fecha = venta.fecha_venta.strftime('%Y-%m-%d')
    payload: dict[str, Any] = {
        'informacion_adicional': f'Forma de pago:{venta.forma_pago}|Caja: {venta.punto_venta}',
        'serie_documento': venta.serie_documento,
        'numero_documento': int(venta.numero_documento),
        'fecha_de_emision': fecha,
        'hora_de_emision': venta.fecha_venta.strftime('%H:%M:%S'),
        'codigo_tipo_operacion': '0101',
        'codigo_tipo_documento': venta.codigo_tipo_documento,
        'codigo_tipo_moneda': MONEDA,
        'fecha_de_vencimiento': fecha,
        'numero_orden_de_compra': '',
        'datos_del_cliente_o_receptor': _cliente(venta),
        'codigo_condicion_de_pago': '01',
    }

    if venta.codigo_condicion_de_pago == CONDICION_CREDITO:
        payload['codigo_condicion_de_pago'] = '02'
        payload['cuotas'] = [_cuota_unica(venta)]

    if venta.descuentos != 0:
        payload['descuentos'] = [_descuento_global(venta, opciones)]

    payload['totales'] = _totales(venta)
    payload['items'] = _items(venta, opciones)
    return payload


def _cliente(venta: Venta) -> dict[str, Any]:
    return {
        'codigo_tipo_documento_identidad': venta.codigo_tipo_documento_identidad,
        'numero_documento': venta.documento_cliente,
        'apellidos_y_nombres_o_razon_social': venta.nombre_cliente,
        'codigo_pais': 'PE',
        'ubigeo': '',
        'direccion': venta.direccion_cliente,
        'correo_electronico': '',
        'telefono': '',
    }


def _cuota_unica(venta: Venta) -> dict[str, Any]:
    vencimiento = venta.fecha_venta.date() + timedelta(days=DIAS_CREDITO)
    return {
        'fecha': vencimiento.strftime('%Y-%m-%d'),
        'codigo_tipo_moneda': MONEDA,
        'monto': venta.total_venta + venta.igv,
    }


def _descuento_global(venta: Venta, opciones: OpcionesVenta) -> dict[str, Any]:
    return {
        'codigo': opciones.descuento_codigo,
        'descripcion': opciones.descuento_descripcion,
        'factor': round(venta.descuentos / venta.suma_subtotales, 5),
        'monto': round(venta.descuentos, 2),
        'base': round(venta.suma_subtotales, 2),
    }


def _totales(venta: Venta) -> dict[str, Any]:
    gravada = venta.igv != 0
    con_descuento = venta.descuentos != 0
    valor_venta = venta.total_venta + venta.descuentos

    totales: dict[str, Any] = {}
    if con_descuento:
        totales['total_descuentos'] = round(venta.total_descuentos + venta.descuentos, 2)
        totales['subtotal_venta'] = valor_venta - venta.total_bolsa_plastica
    totales.update({
        'total_exportacion': 0.00,
        'total_operaciones_gravadas': valor_venta if gravada else 0.00,
        'total_operaciones_inafectas': 0.00,
        'total_operaciones_exoneradas': 0.00 if gravada else valor_venta - venta.total_bolsa_plastica,
        'total_operaciones_gratuitas': round(venta.total_gratuito, 2),
        'total_impuestos_bolsa_plastica': venta.total_bolsa_plastica,
        'total_igv': venta.igv if gravada else 0.00,
        'total_impuestos': venta.igv + venta.total_bolsa_plastica if gravada else 0.00,
        'total_valor': valor_venta if con_descuento else venta.total_venta,
        'total_venta': venta.total_venta + venta.igv,
    })
    return totales


def _items(venta: Venta, opciones: OpcionesVenta) -> list[dict[str, Any]]:
    items = []
    for indice, detalle in enumerate(venta.detalle_ventas):
        item = _item_base(detalle, opciones)
        if indice == 0 and venta.numero_placa:
            item['datos_adicionales'] = _datos_adicionales(venta.numero_placa)
        items.append(_completar_por_afectacion(detalle, item))
    return items


def _item_base(detalle: DetalleVenta, opciones: OpcionesVenta) -> dict[str, Any]:
    item: dict[str, Any] = {
        'codigo_interno': detalle.codigo_producto,
        'descripcion': detalle.nombre_producto,
        'codigo_producto_sunat': '',
        'unidad_de_medida': 'NIU',
        'cantidad': round(detalle.cantidad, 2) if opciones.redondear_cantidad else detalle.cantidad,
        'codigo_tipo_precio': '01',
        'precio_unitario': detalle.precio_producto,
    }
    if detalle.desc_individual != 0 and detalle.monto_total != 0:
        item['precio_unitario'] = detalle.precio_producto - (detalle.desc_individual / round(detalle.cantidad, 2))
        item['descuentos'] = [{
            'codigo': opciones.descuento_codigo,
            'descripcion': opciones.descuento_descripcion,
            'factor': detalle.desc_porcentaje / 100,
            'monto': detalle.desc_individual,
            'base': detalle.sub_total,
        }]
    return item


def _completar_por_afectacion(detalle: DetalleVenta, item: dict[str, Any]) -> dict[str, Any]:
    """Exonerado (20), gravado (10) o gratuito (21) según IGV, precio y monto del ítem."""
    es_oneroso = detalle.precio_producto != 0 and detalle.monto_total != 0
    if es_oneroso and detalle.igv == 0:
        return item_exonerado(detalle, item)
    if es_oneroso:
        return item_gravado(detalle, item)
    return item_gratuito(detalle, item)


def item_exonerado(detalle: DetalleVenta, item: dict[str, Any]) -> dict[str, Any]:
    total = detalle.monto_total if detalle.descuento_total == 0 else detalle.cantidad * detalle.precio_producto
    item.update({
        'valor_unitario': detalle.precio_producto,
        'codigo_tipo_afectacion_igv': '20',
        'total_base_igv': total,
        'porcentaje_igv': 18,
        'total_igv': 0,
        'total_impuestos_bolsa_plastica': detalle.total_impuestos_bolsa_plastica,
        'total_impuestos': 0,
        'total_valor_item': total,
        'total_item': total,
    })
    return item


def item_gravado(detalle: DetalleVenta, item: dict[str, Any]) -> dict[str, Any]:
    base = round(detalle.monto_total / TASA_IGV, 2)
    igv = round(detalle.monto_total - (detalle.monto_total / TASA_IGV), 2)
    item.update({
        'valor_unitario': round(detalle.precio_producto - detalle.igv, 2),
        'codigo_tipo_afectacion_igv': '10',
        'total_base_igv': base,
        'porcentaje_igv': 18,
        'total_igv': igv,
        'total_impuestos_bolsa_plastica': detalle.total_impuestos_bolsa_plastica,
        'total_impuestos': igv,
        'total_valor_item': base,
        'total_item': detalle.monto_total,
    })
    return item


def item_gratuito(detalle: DetalleVenta, item: dict[str, Any]) -> dict[str, Any]:
    valor_referencial = detalle.cantidad * detalle.precio_producto
    item.update({
        'valor_unitario': 0,
        'codigo_tipo_precio': '02',
        'precio_unitario': detalle.precio_producto,
        'codigo_tipo_afectacion_igv': '21',
        'total_base_igv': valor_referencial if detalle.igv == 0 else round(valor_referencial / TASA_IGV, 2),
        'porcentaje_igv': 18,
        'total_igv': 0 if detalle.igv == 0 else round(detalle.monto_total - (detalle.monto_total / TASA_IGV), 2),
        'total_impuestos_bolsa_plastica': detalle.total_impuestos_bolsa_plastica,
        'total_impuestos': 0,
        'total_valor_item': detalle.sub_total,
        'total_item': 0,
    })
    return item


def _datos_adicionales(numero_placa: str) -> list[dict[str, str]]:
    return [{'codigo': '5010', 'descripcion': 'Numero de Placa', 'valor': numero_placa}]
