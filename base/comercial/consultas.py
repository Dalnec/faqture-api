"""Consultas de solo lectura para el dashboard web (listados y vista previa de documentos)."""

from base.comercial.db import get_connection


def _serialize_row(row):
    for k, v in row.items():
        if hasattr(v, 'isoformat'):
            row[k] = v.isoformat()
        elif isinstance(v, (int, float, str, bool, type(None))):
            pass
        else:
            row[k] = str(v)
    return row


def read_ventas_list(estado=None, serie=None, fecha=None, page=1, per_page=100):
    conditions = ["V.num_serie NOT IN ('PRE')"]
    params = []
    if estado:
        conditions.append("V.estado_declaracion = %s")
        params.append(estado)
    if serie:
        conditions.append("V.num_serie = %s")
        params.append(serie)
    if fecha:
        conditions.append("DATE(V.fecha_hora) = %s")
        params.append(fecha)
    where = " AND ".join(conditions)
    offset = (page - 1) * per_page

    count_sql = f"""
        SELECT COUNT(*)
        FROM comercial.ventas V
            LEFT JOIN comercial.cliente C ON C.codigo_cliente = V.codigo_cliente_anulado
            LEFT JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
        WHERE {where}
    """
    sql = f"""
        SELECT V.id_venta, V.num_serie, V.num_documento,
               C.ruc, C.nombres_cliente, V.monto_venta,
               V.estado_declaracion, V.observaciones_declaracion,
               V.fecha_hora, V.external_id,
               TD.codigo_sunat
        FROM comercial.ventas V
            LEFT JOIN comercial.cliente C ON C.codigo_cliente = V.codigo_cliente_anulado
            LEFT JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
        WHERE {where}
        ORDER BY V.fecha_hora DESC
        LIMIT %s OFFSET %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(count_sql, params)
            total = cursor.fetchone()[0]
            cursor.execute(sql, params + [per_page, offset])
            cols = [d[0] for d in cursor.description]
            docs = [_serialize_row(dict(zip(cols, row))) for row in cursor.fetchall()]
    return docs, total


def read_notas_credito_list(estado=None, page=1, per_page=100):
    conditions = ["1=1"]
    params = []
    if estado:
        conditions.append("N.estado_declaracion = %s")
        params.append(estado)
    where = " AND ".join(conditions)
    offset = (page - 1) * per_page

    count_sql = f"""
        SELECT COUNT(*)
        FROM comercial.notas_credito_debito N
            LEFT JOIN comercial.ventas V ON V.id_venta = N.id_referencia
        WHERE {where}
    """
    sql = f"""
        SELECT N.id_notas_credito_debito, N.serie, N.numero,
               N.estado_declaracion, N.observaciones_declaracion,
               N.fecha, N.motivo, N.persona,
               V.num_serie AS serie_ref, V.num_documento AS numero_ref
        FROM comercial.notas_credito_debito N
            LEFT JOIN comercial.ventas V ON V.id_venta = N.id_referencia
        WHERE {where}
        ORDER BY N.id_notas_credito_debito DESC
        LIMIT %s OFFSET %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(count_sql, params)
            total = cursor.fetchone()[0]
            cursor.execute(sql, params + [per_page, offset])
            cols = [d[0] for d in cursor.description]
            docs = [_serialize_row(dict(zip(cols, row))) for row in cursor.fetchall()]
    return docs, total


def read_guias_list(estado=None, page=1, per_page=100):
    conditions = ["1=1"]
    params = []
    if estado:
        conditions.append("G.estado_declaracion = %s")
        params.append(estado)
    where = " AND ".join(conditions)
    offset = (page - 1) * per_page

    count_sql = f"""
        SELECT COUNT(*)
        FROM comercial.guia G
        WHERE {where}
    """
    sql = f"""
        SELECT G.id_guia, G.num_serie AS serie, G.num_documento AS numero,
               G.estado_declaracion, G.motivo_anulado,
               G.fecha_hora AS fecha_emision, G.nombre_representante AS destinatario
        FROM comercial.guia G
        WHERE {where}
        ORDER BY G.id_guia DESC
        LIMIT %s OFFSET %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(count_sql, params)
            total = cursor.fetchone()[0]
            cursor.execute(sql, params + [per_page, offset])
            cols = [d[0] for d in cursor.description]
            docs = [_serialize_row(dict(zip(cols, row))) for row in cursor.fetchall()]
    return docs, total


def read_anulados_list(estado=None, page=1, per_page=100):
    """Ventas con baja; `estado` filtra por estado_declaracion_anulado (PENDIENTE, ENVIADO, ...)."""
    conditions = ["V.estado_declaracion_anulado IS NOT NULL", "V.estado_declaracion_anulado != ''"]
    params = []
    if estado:
        conditions.append("V.estado_declaracion_anulado = %s")
        params.append(estado)
    where = " AND ".join(conditions)
    offset = (page - 1) * per_page
    count_sql = f"SELECT COUNT(*) FROM comercial.ventas V WHERE {where}"
    sql = f"""
        SELECT V.id_venta, V.num_serie, V.num_documento,
               C.ruc, C.nombres_cliente, V.monto_venta,
               V.estado_declaracion, V.estado_declaracion_anulado,
               V.observaciones_declaracion, V.fecha_hora, V.fecha_anulacion
        FROM comercial.ventas V
            LEFT JOIN comercial.cliente C ON C.codigo_cliente = V.codigo_cliente_anulado
        WHERE {where}
        ORDER BY V.fecha_hora DESC
        LIMIT %s OFFSET %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(count_sql, params)
            total = cursor.fetchone()[0]
            cursor.execute(sql, params + [per_page, offset])
            cols = [d[0] for d in cursor.description]
            docs = [_serialize_row(dict(zip(cols, row))) for row in cursor.fetchall()]
    return docs, total


def contar_por_estado(columna: str) -> dict:
    """Conteo de comercial.ventas por estado_declaracion o estado_declaracion_anulado."""
    if columna not in ('estado_declaracion', 'estado_declaracion_anulado'):
        raise ValueError(columna)
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(
                f"SELECT {columna}, COUNT(*) FROM comercial.ventas "
                f"WHERE {columna} IS NOT NULL AND {columna} != '' GROUP BY {columna}"
            )
            conteo = {estado: total for estado, total in cursor.fetchall()}
    conteo['total'] = sum(conteo.values())
    return conteo


def read_venta_payload(id_venta):
    sql_header = """
        SELECT V.id_venta, V.num_serie, V.num_documento,
               V.fecha_hora, TD.codigo_sunat,
               CASE WHEN C.ruc != '' THEN '6' WHEN C.dni != '' THEN '1' ELSE '0' END cliente_tipo_de_documento,
               CASE WHEN C.dni != '' THEN C.dni WHEN C.ruc != '' THEN C.ruc ELSE '00000000' END cliente_numero_de_documento,
               C.nombres_cliente, D.direccion,
               V.monto_venta, V.cod_empleado,
               MP.descripcion AS forma_pago, V.id_puntodeventa,
               V.descuento, V.igv, V.id_tipopago, V.numero_placa,
               V.estado_declaracion, V.estado_declaracion_anulado,
               V.observaciones_declaracion, V.external_id
        FROM comercial.ventas V
            LEFT JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
            LEFT JOIN comercial.cliente C ON C.codigo_cliente = V.codigo_cliente_anulado
            LEFT JOIN comercial.direcciones D ON D.id_direcciones = V.id_direcciones
            LEFT JOIN comercial.metodo_pago MP ON MP.id_metodo_pago = V.id_metodo_pago
        WHERE V.id_venta = %s
    """
    sql_detail = """
        SELECT P.codigo_producto, DV.descripcion, DV.cantidad, DV.monto,
               DV.igv, DV.descuento_individual
        FROM comercial.detalle_venta DV
            LEFT JOIN comercial.producto P ON P.codigo_producto = DV.codigo_producto
        WHERE DV.id_venta = %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(sql_header, (id_venta,))
            row = cursor.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cursor.description]
            header = dict(zip(cols, row))

            cursor.execute(sql_detail, (id_venta,))
            detail_cols = [d[0] for d in cursor.description]
            details = [dict(zip(detail_cols, drow)) for drow in cursor.fetchall()]

    return {'header': _serialize_row(header), 'details': [_serialize_row(d) for d in details]}


def read_nota_credito_payload(id_nc):
    sql_header = """
        SELECT N.id_notas_credito_debito, N.serie, N.numero, N.fecha,
               N.codigo_motivo, N.motivo, N.persona, N.direccion,
               N.estado_declaracion, N.observaciones_declaracion,
               V.num_serie AS serie_ref, V.num_documento AS numero_ref,
               TD.codigo_sunat, V.id_tipodocumento
        FROM comercial.notas_credito_debito N
            LEFT JOIN comercial.ventas V ON V.id_venta = N.id_referencia
            LEFT JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
        WHERE N.id_notas_credito_debito = %s
    """
    sql_detail = """
        SELECT D.codigo_producto, D.descripcion, D.cantidad, D.precio_unitario
        FROM comercial.detalle_notas_credito_debito D
        WHERE D.id_notas_credito_debito = %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(sql_header, (id_nc,))
            row = cursor.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cursor.description]
            header = dict(zip(cols, row))

            cursor.execute(sql_detail, (id_nc,))
            detail_cols = [d[0] for d in cursor.description]
            details = [dict(zip(detail_cols, drow)) for drow in cursor.fetchall()]

    return {'header': _serialize_row(header), 'details': [_serialize_row(d) for d in details]}


def read_guia_payload(id_guia):
    sql_header = """
        SELECT G.id_guia, G.num_serie, G.num_documento,
               G.fecha_hora, TD.codigo_sunat,
               E.direccion AS direccion_emisor, E.telefono AS telefono_emisor,
               CASE WHEN G.ruccliente <> '' THEN '6' WHEN G.dni_cliente <> '' THEN '1' ELSE '0' END cliente_tipo_de_documento,
               CASE WHEN G.dni_cliente <> '' THEN G.dni_cliente WHEN G.ruccliente <> '' THEN G.ruccliente ELSE '00000000' END cliente_numero_de_documento,
               G.nombre_representante AS nombres_cliente, G.direccionllegada AS direccion_cliente,
               G.fecha_traslado, G.num_bultos, G.ubigeo_partida,
               G.direccionpartida, G.ubigeo_llegada, G.direccionllegada,
               G.ructrasnporte, G.transporte, G.licencia, G.placa,
               G.cod_empleado, G.id_puntodeventa,
               G.dni_chofer, G.chofer, G.tipo_transporte, G.peso,
               TG.codigo AS codigo_motivo_traslado, TG.descripcion AS descripcion_motivo_traslado,
               G.descripcion_motivo_otros AS observaciones, G.estado_declaracion, G.motivo_anulado
        FROM comercial.guia G
            LEFT JOIN comercial.empresa E ON E.id_empresa = G.id_empresa
            LEFT JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = G.id_tipo_documento_guia
            LEFT JOIN comercial.tipo_guia TG ON TG.id_tipo_guia = G.id_tipo_guia
        WHERE G.id_guia = %s
    """
    sql_detail = """
        SELECT D.codigo_producto, D.descripcion, D.cantidad, D.unidad_medida, D.monto
        FROM comercial.detalle_guia D
        WHERE D.id_guia = %s
    """
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(sql_header, (id_guia,))
            row = cursor.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cursor.description]
            header = dict(zip(cols, row))

            cursor.execute(sql_detail, (id_guia,))
            detail_cols = [d[0] for d in cursor.description]
            details = [dict(zip(detail_cols, drow)) for drow in cursor.fetchall()]

    return {'header': _serialize_row(header), 'details': [_serialize_row(d) for d in details]}


def read_venta_by_id(id_venta):
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute("""
                SELECT V.id_venta, V.num_serie, V.num_documento,
                       C.ruc, C.nombres_cliente, V.monto_venta,
                       V.estado_declaracion, V.estado_declaracion_anulado, V.observaciones_declaracion,
                       V.fecha_hora, V.external_id, TD.codigo_sunat
                FROM comercial.ventas V
                    LEFT JOIN comercial.cliente C ON C.codigo_cliente = V.codigo_cliente_anulado
                    LEFT JOIN comercial.tipodocumento TD ON TD.id_tipodocumento = V.id_tipodocumento
                WHERE V.id_venta = %s
            """, (id_venta,))
            row = cursor.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cursor.description]
            return _serialize_row(dict(zip(cols, row)))


def pendiente_mas_antiguo():
    """Fecha del comprobante pendiente más antiguo (None si no hay). Para los avisos del dashboard."""
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute("SELECT MIN(fecha_hora) FROM comercial.ventas WHERE estado_declaracion = 'PENDIENTE'")
            fila = cursor.fetchone()
    return fila[0] if fila else None
