"""Pool de conexiones a PostgreSQL y escrituras del resultado de cada envío."""

import threading
from contextlib import contextmanager
from typing import Any, Iterator, NamedTuple

import psycopg2
from psycopg2.pool import ThreadedConnectionPool

from config import get_config
from dominio import Comprobante, EstadoEnvio, ResultadoEnvio, TipoComprobante
from logger import get_logger

log = get_logger()

_pool: ThreadedConnectionPool | None = None
_pool_lock = threading.Lock()

ESTADO_PROCESADO = 'PROCESADO'
ESTADO_PENDIENTE = 'PENDIENTE'
ESTADO_ANULADO = 'ANULADO'
ESTADO_RECHAZADO = 'RECHAZADO'
ESTADO_ERROR = 'ERROR'  # el proveedor no lo registró; se corrige y se reenvía desde el dashboard


# --------------------------------------------------------------------------- pool

def init_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            return
        config = get_config()
        try:
            _pool = ThreadedConnectionPool(
                minconn=1,
                maxconn=10,
                database=config.db_name,
                user=config.db_user,
                password=config.db_pass,
                host=config.db_host,
                port=config.db_port,
            )
            log.info(f'[DB] Pool inicializado | {config.db_host}:{config.db_port}/{config.db_name}')
        except psycopg2.Error as error:
            log.error(f'[DB] Fallo al crear pool | {error}')
            raise


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.closeall()
            _pool = None
            log.info('[DB] Pool cerrado')


@contextmanager
def get_connection() -> Iterator[Any]:
    if _pool is None:
        init_pool()
    cnx = _pool.getconn()
    try:
        yield cnx
    finally:
        _pool.putconn(cnx)


def check_connection() -> bool:
    try:
        with get_connection() as cnx:
            with cnx.cursor() as cursor:
                cursor.execute('SELECT 1')
        return True
    except Exception:
        return False


def _ejecutar(sql: str, params: tuple) -> None:
    """Ejecuta una escritura y hace commit."""
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(sql, params)
        cnx.commit()


# --------------------------------------------------------------------------- empresa

class CredencialesApi(NamedTuple):
    token: str
    url: str


def leer_credenciales_api() -> CredencialesApi | None:
    """URL y token del API de facturación, guardados en comercial.empresa (id_empresa=1)."""
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute('SELECT efactur_empresa, efactur_url FROM comercial.empresa WHERE id_empresa = 1')
            fila = cursor.fetchone()
    if not fila:
        return None
    return CredencialesApi(token=(fila[0] or '').strip(), url=(fila[1] or '').strip())


def read_empresa_full():
    with get_connection() as cnx:
        with cnx.cursor() as cursor:
            cursor.execute(
                'SELECT efactur_empresa, efactur_url, direccion, telefono FROM comercial.empresa WHERE id_empresa = 1'
            )
            return cursor.fetchone()


def actualizar_credenciales_api(token: str, url: str) -> None:
    _ejecutar(
        'UPDATE comercial.empresa SET efactur_empresa = %s, efactur_url = %s WHERE id_empresa = 1',
        (token, url),
    )
    log.info('[DB] Credenciales de empresa actualizadas')


# --------------------------------------------------------------------------- ventas

def actualizar_estado_venta(id_venta: int, estado: str, observacion: str = '') -> None:
    _ejecutar(
        'UPDATE comercial.ventas SET estado_declaracion = %s, observaciones_declaracion = %s WHERE id_venta = %s',
        (estado, observacion, id_venta),
    )
    log.debug(f'[DB] venta id={id_venta} estado={estado}')


def actualizar_estado_venta_sin_observacion(id_venta: int, estado: str) -> None:
    _ejecutar('UPDATE comercial.ventas SET estado_declaracion = %s WHERE id_venta = %s', (estado, id_venta))


def _estado_final(resultado: ResultadoEnvio) -> str:
    """PROCESADO solo si el proveedor registró el comprobante.

    Un rechazo con external_id (Faqture lo registró y SUNAT lo rechazó) queda PROCESADO: el documento
    existe en el proveedor y reenviarlo lo duplicaría. Un rechazo sin external_id (validación, regla de
    negocio, ruta inexistente) queda ERROR: no se emitió nada y hay que corregir y reenviar.
    """
    if resultado.estado is EstadoEnvio.RECHAZADO and not resultado.external_id:
        return ESTADO_ERROR
    return ESTADO_PROCESADO


def _guardar_venta(id_venta: int, resultado: ResultadoEnvio) -> None:
    _ejecutar(
        """UPDATE comercial.ventas
           SET estado_declaracion = %s, observaciones_declaracion = %s,
               external_id = COALESCE(%s, external_id)
           WHERE id_venta = %s""",
        (_estado_final(resultado), resultado.observacion, resultado.external_id, id_venta),
    )


def _guardar_anulacion(id_venta: int, resultado: ResultadoEnvio) -> None:
    if resultado.estado is EstadoEnvio.REGISTRADO:
        _ejecutar(
            """UPDATE comercial.ventas
               SET estado_declaracion = %s, estado_declaracion_anulado = %s, observaciones_declaracion = %s
               WHERE id_venta = %s""",
            (ESTADO_ANULADO, ESTADO_PROCESADO, resultado.observacion, id_venta),
        )
    elif resultado.estado is EstadoEnvio.NO_ENCONTRADO:
        # El API no conoce el documento: se vuelve a PENDIENTE para que se envíe antes de anularlo.
        actualizar_estado_venta_sin_observacion(id_venta, ESTADO_PENDIENTE)
    elif resultado.estado is EstadoEnvio.RECHAZADO:
        # Rechazo definitivo de la baja: se marca para no pedirla otra vez en cada ciclo.
        _ejecutar(
            """UPDATE comercial.ventas
               SET estado_declaracion_anulado = %s, observaciones_declaracion = %s
               WHERE id_venta = %s""",
            (ESTADO_RECHAZADO, resultado.observacion, id_venta),
        )


def _guardar_nota_credito(id_nota: int, resultado: ResultadoEnvio) -> None:
    _ejecutar(
        """UPDATE comercial.notas_credito_debito
           SET observaciones_declaracion = %s, estado_declaracion = %s
           WHERE id_notas_credito_debito = %s""",
        (resultado.observacion, _estado_final(resultado), id_nota),
    )


def _guardar_guia(id_guia: int, resultado: ResultadoEnvio) -> None:
    _ejecutar(
        'UPDATE comercial.guia SET motivo_anulado = %s, estado_declaracion = %s WHERE id_guia = %s',
        (resultado.observacion, _estado_final(resultado), id_guia),
    )


_GUARDAR_POR_TIPO = {
    TipoComprobante.DOCUMENTO: _guardar_venta,
    TipoComprobante.NOTA_VENTA: _guardar_venta,
    TipoComprobante.NOTA_CREDITO: _guardar_nota_credito,
    TipoComprobante.GUIA: _guardar_guia,
    TipoComprobante.ANULACION: _guardar_anulacion,
}


def guardar_resultado(comprobante: Comprobante, resultado: ResultadoEnvio) -> None:
    """Escribe en la tabla de origen el resultado del envío. REINTENTAR no escribe nada."""
    if resultado.estado is EstadoEnvio.REINTENTAR:
        return
    _GUARDAR_POR_TIPO[comprobante.tipo](comprobante.id_origen, resultado)
    log.debug(f'[DB] {comprobante.tipo.value} id={comprobante.id_origen} -> {resultado.estado.value}')
