"""Guías de remisión remitente: lectura desde comercial.guia y armado del JSON."""

from typing import Any

from base.comercial.db import get_connection
from dominio import Comprobante, TipoComprobante

UBIGEO_POR_DEFECTO = '220101'
TRANSPORTE_PUBLICO = 'TRANSPORTE PUBLICO'
LIMITE_POR_CICLO = 5

SQL_CABECERA = f"""
    SELECT
        G.id_guia,
        G.num_serie                 AS serie,
        G.num_documento             AS numero,
        G.fecha_hora,
        TD.codigo_sunat             AS codigo_tipo_documento,
        E.direccion                 AS direccion_emisor,
        E.telefono                  AS telefono_emisor,
        CASE
            WHEN G.ruccliente <> '' THEN '6'
            WHEN G.dni_cliente <> '' THEN '1'
            ELSE '0'
        END                         AS cliente_tipo_documento,
        CASE
            WHEN G.dni_cliente <> '' THEN G.dni_cliente
            WHEN G.ruccliente <> '' THEN G.ruccliente
            ELSE '00000000'
        END                         AS cliente_numero_documento,
        G.nombre_representante      AS cliente_nombre,
        G.direccionllegada          AS direccion_llegada,
        C.email                     AS cliente_email,
        CASE WHEN C.telefono != '' AND C.celular != '' THEN C.telefono || ' - ' || C.celular
             WHEN C.telefono != '' THEN C.telefono
             WHEN C.celular != '' THEN C.celular
             ELSE '' END            AS cliente_telefono,
        G.fecha_traslado,
        G.num_bultos,
        G.direccionpartida          AS direccion_partida,
        G.ructrasnporte             AS ruc_transportista,
        G.transporte                AS razon_social_transportista,
        G.licencia,
        G.placa,
        G.cod_empleado,
        G.id_puntodeventa           AS punto_venta,
        G.dni_chofer,
        G.chofer,
        G.tipo_transporte,
        G.peso,
        TG.codigo                   AS codigo_motivo_traslado,
        TG.descripcion              AS descripcion_motivo_traslado,
        G.descripcion_motivo_otros  AS observaciones
    FROM comercial.guia G
    INNER JOIN comercial.empresa E ON E.id_empresa = G.id_empresa
    INNER JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = G.id_tipo_documento_guia
    INNER JOIN comercial.tipo_guia TG ON TG.id_tipo_guia = G.id_tipo_guia
    INNER JOIN comercial.cliente C
        ON  (G.ruccliente <> '' AND C.ruc = G.ruccliente)
        OR  (G.dni_cliente <> '' AND C.dni = G.dni_cliente)
    WHERE G.estado = 'A' AND G.tipo_transporte IS NOT NULL AND G.estado_declaracion = 'NO DECLARAR'
    ORDER BY G.fecha_hora
    LIMIT {LIMITE_POR_CICLO}
"""

SQL_DETALLE = """
    SELECT codigo_producto, descripcion, cantidad
    FROM comercial.detalle_guia
    WHERE id_guia = %s
"""

Fila = dict[str, Any]


def leer_guias() -> list[Comprobante]:
    return [
        Comprobante(
            tipo=TipoComprobante.GUIA,
            id_origen=int(guia['id_guia']),
            referencia=f"{guia['serie']}-{guia['numero']}",
            payload=construir_payload(guia, detalle),
        )
        for guia, detalle in consultar_guias()
    ]


def consultar_guias() -> list[tuple[Fila, list[Fila]]]:
    guias = []
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(SQL_CABECERA)
            for cabecera in _filas_como_dict(cursor):
                cursor.execute(SQL_DETALLE, (cabecera['id_guia'],))
                guias.append((cabecera, _filas_como_dict(cursor)))
    return guias


def _filas_como_dict(cursor) -> list[Fila]:
    columnas = [c[0] for c in cursor.description]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def construir_payload(guia: Fila, detalle: list[Fila]) -> dict[str, Any]:
    es_transporte_publico = guia['tipo_transporte'] == TRANSPORTE_PUBLICO
    payload: dict[str, Any] = {
        'informacion_adicional': f"Usuario:{guia['cod_empleado']}|Caja: {guia['punto_venta']}",
        'serie_documento': str(guia['serie']),
        'numero_documento': int(guia['numero']),
        'fecha_de_emision': guia['fecha_hora'].strftime('%Y-%m-%d'),
        'hora_de_emision': guia['fecha_hora'].strftime('%H:%M:%S'),
        'codigo_tipo_documento': guia['codigo_tipo_documento'],
        'datos_del_emisor': {
            'codigo_pais': 'PE',
            'ubigeo': UBIGEO_POR_DEFECTO,
            'direccion': guia['direccion_emisor'],
            'correo_electronico': '',
            'telefono': guia['telefono_emisor'],
            'codigo_del_domicilio_fiscal': '0000',
        },
        'datos_del_cliente_o_receptor': {
            'codigo_tipo_documento_identidad': guia['cliente_tipo_documento'],
            'numero_documento': guia['cliente_numero_documento'],
            'apellidos_y_nombres_o_razon_social': guia['cliente_nombre'],
            'codigo_pais': 'PE',
            'ubigeo': '',
            'direccion': guia['direccion_llegada'],
            'correo_electronico': guia['cliente_email'],
            'telefono': guia['cliente_telefono'],
        },
        'observaciones': guia['observaciones'],
        'codigo_modo_transporte': '01' if es_transporte_publico else '02',
        'codigo_motivo_traslado': guia['codigo_motivo_traslado'],
        'descripcion_motivo_traslado': guia['descripcion_motivo_traslado'],
        'fecha_de_traslado': guia['fecha_traslado'].strftime('%Y-%m-%d'),
        'codigo_de_puerto': '',
        'indicador_de_transbordo': False,
        'unidad_peso_total': 'KGM',
        'peso_total': str(guia['peso']),
        'numero_de_bultos': guia['num_bultos'],
        'numero_de_contenedor': '',
        'direccion_partida': _direccion(guia['direccion_partida']),
        'direccion_llegada': _direccion(guia['direccion_llegada']),
    }

    if es_transporte_publico:
        payload['transportista'] = {
            'codigo_tipo_documento_identidad': '6',
            'numero_documento': guia['ruc_transportista'],
            'apellidos_y_nombres_o_razon_social': guia['razon_social_transportista'],
            'numero_mtc': f"X{guia['ruc_transportista']}",
        }
    else:
        apellidos, nombres = _separar_chofer(guia['chofer'])
        payload['chofer'] = {
            'codigo_tipo_documento_identidad': '1',
            'numero_documento': guia['dni_chofer'],
            'nombres': nombres,
            'apellidos': apellidos,
            'numero_licencia': guia['licencia'],
        }
        payload['numero_de_placa'] = guia['placa']

    payload['items'] = [
        {
            'codigo_interno': item['codigo_producto'],
            'descripcion': item['descripcion'],
            'unidad_de_medida': 'NIU',
            'cantidad': round(float(item['cantidad']), 2),
        }
        for item in detalle
    ]
    return payload


def _direccion(direccion: str) -> dict[str, str]:
    return {'ubigeo': UBIGEO_POR_DEFECTO, 'direccion': direccion, 'codigo_del_domicilio_fiscal': '0000'}


def _separar_chofer(chofer: str) -> tuple[str, str]:
    """El POS guarda el chofer como 'APELLIDOS,NOMBRES'."""
    partes = chofer.split(',')
    return partes[0], partes[1]
