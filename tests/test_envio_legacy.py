from unittest.mock import patch

import requests

from dominio import CategoriaError, Comprobante, EstadoEnvio, TipoComprobante
from envio.legacy import EmisorLegacy
from tests.conftest import FakeResponse

URL = 'http://hub.example.com/documents/tenant'


def _emisor():
    return EmisorLegacy(URL, 'tok')


def _enviar(comprobante, respuesta):
    with patch('envio.legacy.requests.request', return_value=respuesta) as request:
        resultado = _emisor().enviar(comprobante)
    return resultado, request


def test_exito_guarda_resumen_y_external_id(factura):
    respuesta = FakeResponse(200, {'data': {
        'cod_sale': '10', 'filename': 'F001-100.xml', 'state': 'ACEPTADO', 'external_id': 'ext-1',
    }})
    resultado, request = _enviar(factura, respuesta)

    assert resultado.estado is EstadoEnvio.REGISTRADO
    assert resultado.observacion == '10;filename:F001-100.xml;estado:ACEPTADO'
    assert resultado.external_id == 'ext-1'
    assert resultado.categoria_error is None

    metodo, url = request.call_args.args
    cuerpo = request.call_args.kwargs['json']
    assert (metodo, url) == ('POST', URL)
    assert cuerpo['id_venta'] == 10  # este API identifica la venta por id_venta
    assert cuerpo['serie_documento'] == 'F001'
    assert request.call_args.kwargs['headers']['Authorization'] == 'Bearer tok'


def test_rechazo_guarda_el_json_de_error(factura):
    resultado, _ = _enviar(factura, FakeResponse(400, {'success': False, 'message': 'RUC invalido'}))

    assert resultado.estado is EstadoEnvio.RECHAZADO
    assert 'RUC invalido' in resultado.observacion
    assert resultado.error == 'RUC invalido'
    assert resultado.categoria_error is CategoriaError.RECHAZO


def test_credenciales_invalidas_se_reintentan(factura):
    resultado, _ = _enviar(factura, FakeResponse(401, {'message': 'Unauthorized'}))

    assert resultado.estado is EstadoEnvio.REINTENTAR
    assert resultado.categoria_error is CategoriaError.CREDENCIAL


def test_error_de_red_se_reintenta(factura):
    with patch('envio.legacy.requests.request', side_effect=requests.ConnectionError('sin red')):
        resultado = _emisor().enviar(factura)

    assert resultado.estado is EstadoEnvio.REINTENTAR
    assert resultado.categoria_error is CategoriaError.CONEXION


def test_respuesta_no_json_se_reintenta(factura):
    resultado, _ = _enviar(factura, FakeResponse(502, None, text='<html>Bad gateway</html>'))
    assert resultado.estado is EstadoEnvio.REINTENTAR


def _anulacion():
    return Comprobante(TipoComprobante.ANULACION, 7, 'B001-5', {'external_id': 'e', 'motivo': 'x'})


def test_anulacion_usa_put_por_id():
    _, request = _enviar(_anulacion(), FakeResponse(200, {'data': {'cod_sale': '7', 'filename': 'f', 'state': 'ok'}}))
    assert request.call_args.args == ('PUT', f'{URL}/api/7')
    assert request.call_args.kwargs['json'] is None


def test_anulacion_de_documento_inexistente():
    resultado, _ = _enviar(_anulacion(), FakeResponse(404, {'message': 'Document not found!'}))
    assert resultado.estado is EstadoEnvio.NO_ENCONTRADO


def test_anulacion_con_otro_error_se_reintenta():
    resultado, _ = _enviar(_anulacion(), FakeResponse(500, {'message': 'boom'}))
    assert resultado.estado is EstadoEnvio.REINTENTAR


def test_200_sin_confirmacion_se_reintenta(factura):
    for cuerpo in ({}, {'data': {}}, {'data': {'cod_sale': '10'}}, ['ok']):
        resultado, _ = _enviar(factura, FakeResponse(200, cuerpo))
        assert resultado.estado is EstadoEnvio.REINTENTAR, cuerpo
