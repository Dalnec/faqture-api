"""Ayudas del dashboard: observación legible y avisos de credenciales."""

from gui.dashboard import advertencias_credenciales, leer_observacion


def test_observacion_json():
    assert leer_observacion('{"status": 400, "message": "x"}') == {'status': 400, 'message': 'x'}


def test_observacion_de_baja():
    texto = 'baja:41;enviada:2026-12-14 19:53;ticket:179;SUNAT:PENDIENTE'
    assert leer_observacion(texto) == {
        'baja': '41', 'enviada': '2026-12-14 19:53', 'ticket': '179', 'SUNAT': 'PENDIENTE',
    }


def test_observacion_de_envio():
    datos = leer_observacion('F001-100;filename:20123-01-F001-100;estado:Aceptado')
    assert datos == {'comprobante': 'F001-100', 'filename': '20123-01-F001-100', 'estado': 'Aceptado'}


def test_observacion_vacia():
    assert leer_observacion(None) == {}


def test_avisos_con_faqture():
    assert advertencias_credenciales('faqture', 'https://demo.faqture.com/api', 'stk_abc') == []
    avisos = advertencias_credenciales('faqture', 'https://faqtureapi.tsifactur.com/documents/demo', '$2a$10$x')
    assert len(avisos) == 2


def test_aviso_credenciales_de_faqture_con_legacy():
    assert advertencias_credenciales('legacy', 'https://demo.faqture.com/api', 'stk_abc')
    assert advertencias_credenciales('legacy', 'https://faqtureapi.tsifactur.com/documents/demo', '$2a$10$x') == []
