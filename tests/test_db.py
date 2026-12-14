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
def test_venta_queda_procesada_con_observacion(estado):
    ejecutar = _guardar(TipoComprobante.DOCUMENTO, ResultadoEnvio(estado, 'obs', external_id='ext'))
    sql, params = ejecutar.call_args.args
    assert 'comercial.ventas' in sql
    assert params == ('PROCESADO', 'obs', 'ext', 5)


def test_anulacion_registrada():
    ejecutar = _guardar(TipoComprobante.ANULACION, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert ejecutar.call_args.args[1] == ('ANULADO', 'PROCESADO', 'obs', 5)


def test_anulacion_de_documento_inexistente_vuelve_a_pendiente():
    ejecutar = _guardar(TipoComprobante.ANULACION, ResultadoEnvio(EstadoEnvio.NO_ENCONTRADO))
    assert ejecutar.call_args.args[1] == ('PENDIENTE', 5)


def test_anulacion_rechazada_no_se_vuelve_a_pedir():
    ejecutar = _guardar(TipoComprobante.ANULACION, ResultadoEnvio(EstadoEnvio.RECHAZADO, 'obs'))
    assert ejecutar.call_args.args[1] == ('RECHAZADO', 'obs', 5)


def test_nota_credito_y_guia():
    nc = _guardar(TipoComprobante.NOTA_CREDITO, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert 'notas_credito_debito' in nc.call_args.args[0]
    guia = _guardar(TipoComprobante.GUIA, ResultadoEnvio(EstadoEnvio.REGISTRADO, 'obs'))
    assert 'comercial.guia' in guia.call_args.args[0]
