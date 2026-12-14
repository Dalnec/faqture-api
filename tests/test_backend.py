from unittest.mock import MagicMock

import requests

from envio import backend
from envio.backend import ReportadorErrores, SincronizadorConfig


class Reloj:
    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


def _reportador(monkeypatch):
    post = MagicMock()
    monkeypatch.setattr(backend.requests, 'post', post)
    monkeypatch.setattr(backend, 'get_client_id', lambda: 'cid')
    reloj = Reloj()
    return ReportadorErrores('http://panel', 'Moyo', reloj=reloj), post, reloj


def test_no_repite_el_mismo_error_dentro_de_la_hora(monkeypatch):
    reportador, post, reloj = _reportador(monkeypatch)

    reportador.reportar('credential', 'F001-1', '401')
    reportador.reportar('credential', 'F001-1', '401')
    reloj.ahora += backend.REPETIR_REPORTE_SEGUNDOS
    reportador.reportar('credential', 'F001-1', '401')

    assert post.call_count == 2


def test_errores_distintos_si_se_reportan(monkeypatch):
    reportador, post, _ = _reportador(monkeypatch)

    reportador.reportar('credential', 'F001-1', '401')
    reportador.reportar('credential', 'F001-2', '401')
    reportador.reportar('rejection', 'F001-1', 'RUC inválido')

    assert post.call_count == 3


def test_si_el_panel_no_responde_deja_de_reportar_un_tiempo(monkeypatch):
    reportador, post, reloj = _reportador(monkeypatch)
    post.side_effect = requests.ConnectionError('caído')

    reportador.reportar('connection', 'F001-1', 'timeout')
    reportador.reportar('connection', 'F001-2', 'timeout')
    assert post.call_count == 1

    reloj.ahora += backend.SILENCIO_TRAS_FALLO_SEGUNDOS
    post.side_effect = None
    reportador.reportar('connection', 'F001-2', 'timeout')
    assert post.call_count == 2


def test_sin_backend_url_no_hace_nada(monkeypatch):
    post = MagicMock()
    monkeypatch.setattr(backend.requests, 'post', post)
    ReportadorErrores('').reportar('credential', 'F001-1', '401')
    post.assert_not_called()


def _sincronizador(monkeypatch):
    respuesta = MagicMock()
    respuesta.json.return_value = {'paused': False, 'updates': []}
    get = MagicMock(return_value=respuesta)
    monkeypatch.setattr(backend.requests, 'get', get)
    monkeypatch.setattr(backend, 'get_client_id', lambda: 'cid')
    reloj = Reloj()
    return SincronizadorConfig('http://panel', reloj=reloj), get, reloj


def test_sincroniza_al_arrancar_y_luego_cada_intervalo(monkeypatch):
    sincronizador, get, reloj = _sincronizador(monkeypatch)

    sincronizador.sincronizar(300)
    reloj.ahora += 299
    sincronizador.sincronizar(300)
    assert get.call_count == 2  # pausa + credenciales, una sola vez

    reloj.ahora += 1
    sincronizador.sincronizar(300)
    assert get.call_count == 4


def test_urgente_consulta_al_minuto(monkeypatch):
    sincronizador, get, reloj = _sincronizador(monkeypatch)

    sincronizador.sincronizar(300)
    reloj.ahora += backend.INTERVALO_URGENTE_SEGUNDOS
    sincronizador.sincronizar(300, urgente=True)

    assert get.call_count == 4
