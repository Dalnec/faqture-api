"""Qué escribe guardar_resultado en cada tabla según el tipo y el estado del envío."""

from unittest.mock import patch

import pytest

from base.comercial import db
from dominio import Comprobante, EstadoEnvio, ResultadoEnvio, TipoComprobante


def _guardar(tipo, resultado):
    with patch.object(db, '_ejecutar') as ejecutar:
        db.guardar_resultado(Comprobante(tipo, 5, 'X-1'), resultado)
    return ejecutar


def test_reintentar_no_escribe_nada():
    ejecutar = _guardar(TipoComprobante.DOCUMENTO, ResultadoEnvio.reintentar(None, 'red'))
    ejecutar.assert_not_called()


@pytest.mark.parametrize('estado', [EstadoEnvio.REGISTRADO, EstadoEnvio.RECHAZADO])
def test_venta_con_external_id_queda_procesada(estado):
    # RECHAZADO con external_id: Faqture la registró y SUNAT la rechazó; reenviarla la duplicaría.
    ejecutar = _guardar(TipoComprobante.DOCUMENTO, ResultadoEnvio(estado, 'obs', external_id='ext'))
    sql, params = ejecutar.call_args.args
    assert 'comercial.ventas' in sql
    assert params == ('PROCESADO', 'obs', 'ext', 5)


@pytest.mark.parametrize('tipo, tabla, posicion_estado', [
    (TipoComprobante.DOCUMENTO, 'comercial.ventas', 0),
    (TipoComprobante.NOTA_VENTA, 'comercial.ventas', 0),
    (TipoComprobante.NOTA_CREDITO, 'notas_credito_debito', 1),
    (TipoComprobante.GUIA, 'comercial.guia', 1),
])
def test_rechazo_sin_registro_queda_en_error(tipo, tabla, posicion_estado):
    ejecutar = _guardar(tipo, ResultadoEnvio(EstadoEnvio.RECHAZADO, 'obs', error='RUC inválido'))
    sql, params = ejecutar.call_args.args
    assert tabla in sql
    assert params[posicion_estado] == 'ERROR'


def test_venta_registrada_sin_external_id_queda_procesada():
    ejecutar = _guardar(TipoComprobante.DOCUMENTO, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert ejecutar.call_args.args[1][0] == 'PROCESADO'


def test_anulacion_registrada():
    ejecutar = _guardar(TipoComprobante.ANULACION, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert ejecutar.call_args.args[1] == ('ANULADO', 'PROCESADO', 'obs', 5)


def test_anulacion_de_documento_inexistente_vuelve_a_pendiente():
    ejecutar = _guardar(TipoComprobante.ANULACION, ResultadoEnvio(EstadoEnvio.NO_ENCONTRADO))
    assert ejecutar.call_args.args[1] == ('PENDIENTE', 5)


def test_anulacion_rechazada_no_se_vuelve_a_pedir():
    ejecutar = _guardar(TipoComprobante.ANULACION, ResultadoEnvio(EstadoEnvio.RECHAZADO, 'obs'))
    assert ejecutar.call_args.args[1] == ('ANULADO', 'RECHAZADO', 'obs', 5)


@pytest.mark.parametrize('tipo', [TipoComprobante.ANULACION, TipoComprobante.CONSULTA_ANULACION])
@pytest.mark.parametrize('estado, estado_baja', [
    (EstadoEnvio.EN_ESPERA, 'ENVIADO'),
    (EstadoEnvio.REGISTRADO, 'PROCESADO'),
    (EstadoEnvio.SIN_RESPUESTA, 'ERROR'),
])
def test_estado_de_la_baja(tipo, estado, estado_baja):
    ejecutar = _guardar(tipo, ResultadoEnvio(estado, 'baja:41'))
    assert ejecutar.call_args.args[1] == ('ANULADO', estado_baja, 'baja:41', 5)


def test_consulta_de_baja_que_no_se_pudo_hacer_no_escribe():
    ejecutar = _guardar(TipoComprobante.CONSULTA_ANULACION, ResultadoEnvio.reintentar(None, 'error 400'))
    ejecutar.assert_not_called()


def test_pedir_baja_de_nuevo_desde_el_dashboard():
    with patch.object(db, '_ejecutar') as ejecutar:
        db.actualizar_estado_baja(5, 'PENDIENTE')
    sql, params = ejecutar.call_args.args
    assert "codigo_cliente = 'ANULADO'" in sql
    assert params == ('PROCESADO', 'PENDIENTE', 5)


def test_nota_credito_y_guia():
    nc = _guardar(TipoComprobante.NOTA_CREDITO, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert 'notas_credito_debito' in nc.call_args.args[0]
    guia = _guardar(TipoComprobante.GUIA, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert 'comercial.guia' in guia.call_args.args[0]
