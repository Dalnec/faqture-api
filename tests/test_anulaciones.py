"""Seguimiento de bajas: formato de la observación y lector de bajas en espera."""

from datetime import datetime

from dominio import SeguimientoBaja, TipoComprobante
from models.comercial.anulaciones import _consulta_de_baja


def test_observacion_corta_ida_y_vuelta():
    texto = SeguimientoBaja(41, datetime(2026, 12, 14, 19, 53), archivo='X-RC-006', ticket='179', sunat='PENDIENTE').a_texto()

    assert texto == 'baja:41;enviada:2026-12-14 19:53;archivo:X-RC-006;ticket:179;SUNAT:PENDIENTE'
    assert SeguimientoBaja.id_desde_texto(texto) == 41
    assert SeguimientoBaja.enviada_desde_texto(texto) == datetime(2026, 12, 14, 19, 53)


def test_observacion_sin_datos():
    assert SeguimientoBaja.id_desde_texto('{"status": 400}') is None
    assert SeguimientoBaja.enviada_desde_texto(None) is None


def test_lector_arma_la_consulta():
    consulta = _consulta_de_baja(664435, 'B001', '35114', 'baja:41')

    assert consulta.tipo is TipoComprobante.CONSULTA_ANULACION
    assert consulta.referencia == 'B001-35114'
    assert consulta.payload == {'id_baja': 41, 'enviada': None}


def test_lector_omite_filas_sin_id_de_baja():
    assert _consulta_de_baja(1, 'B001', '1', 'texto editado a mano') is None
