"""EmisorFaqture con el SDK real y respuestas reales de Faqture (tests/fixtures/faqture)."""

import requests

from dominio import CategoriaError, Comprobante, EstadoEnvio, TipoComprobante
from envio.faqture import EmisorFaqture, adaptar_guia
from tests.conftest import FakeResponse, FakeSession, respuesta_faqture
from vendor.faqture_client import FaqtureClient

BASE = 'https://demo.faqture.com/api'


def _emisor(*respuestas):
    sesion = FakeSession(*respuestas)
    cliente = FaqtureClient(BASE, 'stk_test', session=sesion, sleep=lambda _: None)
    return EmisorFaqture(BASE, 'stk_test', cliente=cliente), sesion


def test_documento_aceptado(factura):
    emisor, sesion = _emisor(FakeResponse(201, respuesta_faqture('document-accepted.json')))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REGISTRADO
    assert resultado.external_id
    assert resultado.observacion.startswith('F001-100;filename:')
    assert resultado.categoria_error is None
    llamada = sesion.llamadas[0]
    assert (llamada['method'], llamada['url']) == ('POST', f'{BASE}/documents')
    assert 'id_venta' not in llamada['json']


def test_documento_rechazado_por_sunat(factura):
    emisor, _ = _emisor(FakeResponse(201, respuesta_faqture('document-rejected.json')))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.RECHAZADO
    assert resultado.external_id == '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d'
    assert '2017' in resultado.observacion
    assert resultado.categoria_error is CategoriaError.RECHAZO


def test_documento_en_excepcion_queda_registrado(factura):
    # Faqture se encarga del reenvío; aquí solo se guarda el external_id.
    emisor, _ = _emisor(FakeResponse(200, respuesta_faqture('document-exception.json')))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REGISTRADO
    assert resultado.external_id


def test_documento_pendiente_de_envio(factura):
    emisor, _ = _emisor(FakeResponse(201, respuesta_faqture('document-pending-submission.json')))
    assert emisor.enviar(factura).estado is EstadoEnvio.REGISTRADO


def test_error_de_validacion(factura):
    emisor, _ = _emisor(FakeResponse(400, respuesta_faqture('error-validation.json')))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.RECHAZADO
    assert 'Serie inválida' in resultado.observacion
    assert resultado.categoria_error is CategoriaError.RECHAZO


def test_token_invalido_se_reintenta(factura):
    # El SDK repite una vez ante 401 y luego lanza AuthenticationError.
    emisor, _ = _emisor(FakeResponse(401, {'message': 'Unauthorized'}), FakeResponse(401, {'message': 'Unauthorized'}))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REINTENTAR
    assert resultado.categoria_error is CategoriaError.CREDENCIAL


def test_timeout_reconcilia_por_serie_y_numero(factura):
    # POST ambiguo -> consulta de estado -> devuelve lo que Faqture ya tenía, sin duplicar.
    emisor, sesion = _emisor(
        requests.Timeout('lento'),
        FakeResponse(200, respuesta_faqture('document-accepted.json')),
    )
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REGISTRADO
    assert [c['method'] for c in sesion.llamadas] == ['POST', 'GET']


def test_sin_red_se_reintenta(factura):
    # POST ambiguo + consulta de estado con sus reintentos: todo falla por red.
    emisor, _ = _emisor(*[requests.ConnectionError('sin red')] * 10)
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REINTENTAR
    assert resultado.categoria_error is CategoriaError.CONEXION


def test_nota_de_venta_no_soportada():
    emisor, _ = _emisor()
    assert not emisor.soporta(TipoComprobante.NOTA_VENTA)
    assert emisor.soporta(TipoComprobante.DOCUMENTO)


def test_anulacion_aceptada():
    emisor, sesion = _emisor(FakeResponse(201, respuesta_faqture('annulment-accepted.json')))
    anulacion = Comprobante(TipoComprobante.ANULACION, 7, 'F001-5', {
        'external_id': 'ext-9', 'motivo': 'Error en datos', 'fecha_de_emision': '2026-12-01',
    })
    resultado = emisor.enviar(anulacion)

    assert resultado.estado is EstadoEnvio.REGISTRADO
    cuerpo = sesion.llamadas[0]['json']
    assert cuerpo == {
        'items': [{'externalId': 'ext-9', 'reason': 'Error en datos'}],
        'referenceDate': '2026-12-01',
    }


def test_anulacion_sin_external_id_no_llama_al_api():
    emisor, sesion = _emisor()
    anulacion = Comprobante(TipoComprobante.ANULACION, 7, 'F001-5', {'external_id': None, 'motivo': 'x'})

    assert emisor.enviar(anulacion).estado is EstadoEnvio.RECHAZADO
    assert sesion.llamadas == []


def test_guia_adaptada_al_formato_faqture():
    guia = adaptar_guia({'numero_de_placa': 'abc-123', 'peso_total': '12.5', 'serie_documento': 'T001'})

    assert 'numero_de_placa' not in guia
    assert guia['vehiculo'] == {'numero_de_placa': 'ABC123'}
    assert guia['peso_total'] == 12.5


def test_ruta_no_encontrada_al_emitir_se_reintenta_como_credencial(factura):
    # p. ej. efactur_url con la URL del proveedor legacy: el 404 no es culpa del comprobante.
    cuerpo = {'status': 'error', 'message': 'Ruta no encontrada'}
    emisor, _ = _emisor(FakeResponse(404, cuerpo))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REINTENTAR
    assert resultado.categoria_error is CategoriaError.CREDENCIAL
    assert 'URL de Faqture incorrecta' in resultado.error


def test_falla_interna_de_faqture_como_400_se_reintenta(factura):
    # Faqture devolvió un error de su propia BD como 400: el comprobante no tiene la culpa.
    cuerpo = {'message': 'Failed query: SELECT key, value_json FROM public.global_settings\nparams: ',
              'error': 'Bad Request', 'statusCode': 400}
    emisor, _ = _emisor(FakeResponse(400, cuerpo))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REINTENTAR
    assert resultado.categoria_error is CategoriaError.CONEXION


_YA_REGISTRADO = {'message': 'El comprobante F001-100 ya se encuentra registrado y no puede ser modificado.',
                  'error': 'Bad Request', 'statusCode': 400}


def test_documento_ya_registrado_devuelve_el_existente(factura):
    # Venta anulada en el POS que ya estaba declarada: se reenvía antes de pedir la baja.
    emisor, sesion = _emisor(FakeResponse(400, _YA_REGISTRADO),
                             FakeResponse(200, respuesta_faqture('document-accepted.json')))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.REGISTRADO
    assert resultado.external_id
    consulta = sesion.llamadas[1]
    assert (consulta['method'], consulta['url']) == ('GET', f'{BASE}/documents/status')
    assert consulta['params']['serie'] == 'F001'


def test_ya_registrado_pero_no_encontrado_queda_rechazado(factura):
    emisor, _ = _emisor(FakeResponse(400, _YA_REGISTRADO),
                        FakeResponse(404, {'message': 'Documento no encontrado', 'statusCode': 404}))
    resultado = emisor.enviar(factura)

    assert resultado.estado is EstadoEnvio.RECHAZADO
    assert 'ya se encuentra registrado' in resultado.error
