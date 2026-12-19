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


# ---------------------------------------------------------------- clave, CSRF y acciones
import re  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402

import pausa_local  # noqa: E402
from gui import avisos, dashboard, registros, seguridad  # noqa: E402
from tests.test_procesos import _config  # noqa: E402

LOCAL = 'http://127.0.0.1:5555'


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    ini = tmp_path / 'config.ini'
    ini.write_text(f"[GUI]\nCLAVE_HASH = {seguridad.generar_hash('clave-tecnico')}\n")
    monkeypatch.setitem(dashboard.app.config, 'CLAVE_CONFIG', ini)
    monkeypatch.setattr(seguridad, 'guardia', seguridad.Guardia())
    monkeypatch.setattr(dashboard, 'get_config', lambda: _config(db_state=True, db_time='10:50', db_time2='17:30'))
    monkeypatch.setattr(dashboard, '_db_conectada', lambda: True)
    monkeypatch.setattr(dashboard, 'contar_por_estado', lambda columna: {'total': 0})
    monkeypatch.setattr(dashboard, 'read_empresa_full', lambda: ('stk_x', 'https://demo.faqture.com/api', '', ''))
    monkeypatch.setattr(pausa_local, 'ARCHIVO', tmp_path / 'pausa.json')
    monkeypatch.setattr(registros, 'LOG_DIR', tmp_path)
    cliente = dashboard.app.test_client()
    cliente.ini = ini
    return cliente


def _csrf(cliente) -> str:
    html = cliente.get('/', base_url=LOCAL).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


def _post(cliente, ruta, token, cuerpo=None, **cabeceras):
    return cliente.post(ruta, base_url=LOCAL, json=cuerpo or {}, headers={'X-CSRF-Token': token, **cabeceras})


def _entrar(cliente) -> str:
    respuesta = _post(cliente, '/api/acceso', _csrf(cliente), {'clave': 'clave-tecnico'})
    assert respuesta.status_code == 200
    return respuesta.get_json()['csrf']


def test_ver_es_libre(cliente):
    respuesta = cliente.get('/', base_url=LOCAL)
    assert respuesta.status_code == 200
    assert 'Acciones bloqueadas' in respuesta.get_data(as_text=True)


def test_host_ajeno_se_rechaza(cliente):
    assert cliente.get('/', base_url='http://otro-sitio.com').status_code == 400


def test_post_sin_token_csrf(cliente):
    _csrf(cliente)
    assert cliente.post('/api/pausa', base_url=LOCAL, json={}).status_code == 403


def test_post_desde_otra_web(cliente):
    token = _entrar(cliente)
    respuesta = _post(cliente, '/api/pausa', token, {'minutos': 30}, Origin='https://otro-sitio.com')
    assert respuesta.status_code == 403
    assert pausa_local.leer() is None


def test_accion_pide_clave_y_luego_funciona(cliente):
    respuesta = _post(cliente, '/api/pausa', _csrf(cliente), {'minutos': 30})
    assert respuesta.status_code == 401 and respuesta.get_json()['requiere_clave']
    token = _entrar(cliente)
    assert _post(cliente, '/api/pausa', token, {'minutos': 30, 'motivo': 'prueba'}).status_code == 200
    assert pausa_local.leer()['motivo'] == 'prueba'
    assert _post(cliente, '/api/pausa/reanudar', token).status_code == 200
    assert pausa_local.leer() is None


def test_clave_incorrecta(cliente):
    respuesta = _post(cliente, '/api/acceso', _csrf(cliente), {'clave': 'otra'})
    assert respuesta.status_code == 401
    assert 'incorrecta' in respuesta.get_json()['error']


def test_sesion_vence_a_los_15_minutos(cliente, monkeypatch):
    token = _entrar(cliente)
    reloj = seguridad.time.time() + seguridad.SESION_SEGUNDOS + 1
    monkeypatch.setattr(seguridad.time, 'time', lambda: reloj)
    assert _post(cliente, '/api/pausa', token, {'minutos': 30}).status_code == 401


def test_cambiar_la_clave_cierra_las_sesiones(cliente):
    token = _entrar(cliente)
    seguridad.guardar_hash(seguridad.generar_hash('clave-nueva'), cliente.ini)
    assert _post(cliente, '/api/pausa', token, {'minutos': 30}).status_code == 401


def test_sin_clave_definida_las_acciones_quedan_bloqueadas(cliente):
    cliente.ini.write_text('[GUI]\n')
    respuesta = _post(cliente, '/api/pausa', _csrf(cliente), {'minutos': 30})
    assert respuesta.status_code == 403 and respuesta.get_json()['sin_clave']
    assert cliente.get('/', base_url=LOCAL).status_code == 200


def test_paginas_protegidas_redirigen_al_acceso(cliente):
    for ruta in ('/logs', '/empresa'):
        respuesta = cliente.get(ruta, base_url=LOCAL)
        assert respuesta.status_code == 302 and '/acceso' in respuesta.headers['Location']


def test_formulario_de_acceso(cliente):
    token = _csrf(cliente)
    respuesta = cliente.post('/acceso', base_url=LOCAL,
                             data={'clave': 'clave-tecnico', 'csrf_token': token, 'siguiente': '/logs'})
    assert respuesta.status_code == 302 and respuesta.headers['Location'].endswith('/logs')
    assert cliente.get('/logs', base_url=LOCAL).status_code == 200


def test_logs_filtrados(cliente, tmp_path):
    (tmp_path / 'faqture.log').write_text(
        '2026-12-18 10:00:00 [INFO    ] [main:1] arranque\n'
        '2026-12-18 10:00:01 [ERROR   ] [x:1] falló algo\n'
        'Traceback (most recent call last):\n  línea\n'
        '2026-12-18 10:00:02 [DEBUG   ] [x:2] detalle\n', encoding='utf-8')
    _entrar(cliente)
    datos = cliente.get('/api/logs?archivo=general&nivel=WARNING', base_url=LOCAL).get_json()
    assert [e['nivel'] for e in datos['entradas']] == ['ERROR']
    assert 'Traceback' in datos['entradas'][0]['texto']
    assert cliente.get('/logs/descargar/general', base_url=LOCAL).status_code == 200
    assert cliente.get('/logs/descargar/..', base_url=LOCAL).status_code == 404


def test_leer_final_no_carga_todo(tmp_path):
    archivo = tmp_path / 'faqture.log'
    archivo.write_text(''.join(f'2026-12-18 10:00:00 [INFO    ] [m:1] linea {i}\n' for i in range(5000)))
    entradas = registros.leer_final(archivo, leer_bytes=4096, maximo=10)
    assert len(entradas) == 10 and entradas[-1]['texto'].endswith('linea 4999')


def test_parcial_de_portada(cliente):
    assert 'Todo en orden' in cliente.get('/parcial/portada', base_url=LOCAL).get_data(as_text=True) \
        or 'aviso' in cliente.get('/parcial/portada', base_url=LOCAL).get_data(as_text=True)


# ---------------------------------------------------------------- avisos de la portada

AHORA = datetime(2026, 12, 18, 12, 0)


def _avisos(config=None, servicio=None, **cambios):
    datos = dict(config=config or _config(), servicio=servicio or {'respaldo': {}}, db_ok=True,
                 stats={}, bajas={}, pausa=None, pendiente_desde=None, ahora=AHORA)
    datos.update(cambios)
    return avisos.calcular(**datos)


def test_todo_en_orden():
    assert _avisos() == []


def test_avisos_de_envio():
    textos = [a['texto'] for a in _avisos(
        db_ok=False, stats={'ERROR': 3, 'PENDIENTE': 5}, pendiente_desde=AHORA - timedelta(hours=2),
        servicio={'corte': 'credential', 'pausado': True, 'respaldo': {}},
    )]
    assert textos[0].startswith('No hay conexión con la base')
    assert any('rechaza las credenciales' in t for t in textos)
    assert any(t.startswith('3 comprobante(s) con error') for t in textos)
    assert any('5 comprobante(s) pendiente(s)' in t and 'hace 2 h' in t for t in textos)
    assert any('panel central de TSI' in t for t in textos)


def test_pendientes_recientes_no_avisan():
    assert _avisos(stats={'PENDIENTE': 2}, pendiente_desde=AHORA - timedelta(minutes=20)) == []


def test_aviso_pausa_local():
    aviso, = _avisos(pausa={'hasta': '2026-12-18T12:30:00', 'motivo': 'certificado'})
    assert aviso['accion'] == 'reanudar'
    assert 'hasta las 12:30' in aviso['texto'] and 'certificado' in aviso['texto']


def test_avisos_de_backup():
    config = _config(db_state=True, db_drive=True)
    viejo = (AHORA - timedelta(hours=30)).isoformat()
    assert _avisos(config, {'respaldo': {}})[0]['texto'] == 'Aún no hay copia local de la base.'
    reciente = (AHORA - timedelta(hours=2)).isoformat()
    assert _avisos(config, {'respaldo': {'ultimo': reciente}}) == []
    pendiente = _avisos(config, {'respaldo': {'ultimo': reciente, 'subido': viejo, 'pendientes': ['1'],
                                              'subida': 'Pendiente de aprobación de TSI', 'huella': 'ab12cd34'}})
    assert pendiente[0]['accion'] == 'subir-ahora' and 'ab12cd34' in pendiente[0]['texto']
    assert _avisos(config, {'respaldo': {'ultimo': reciente, 'subido': reciente, 'pendientes': ['1']}}) == []


def test_logs_viejos_con_color_ansi(tmp_path):
    archivo = tmp_path / 'faqture.log'
    archivo.write_text('2026-12-14 16:51:07 [\x1b[31mERROR\x1b[0m] [main:40] algo\n')
    assert registros.leer_final(archivo) == [{'nivel': 'ERROR', 'texto': '2026-12-14 16:51:07 [ERROR] [main:40] algo'}]


def test_el_archivo_de_log_no_lleva_color(tmp_path):
    import logging

    from logger import LOG_DATE, LOG_FORMAT, ColorFormatter
    registro = logging.LogRecord('x', logging.ERROR, __file__, 1, 'falla', None, None)
    ColorFormatter(LOG_FORMAT, datefmt=LOG_DATE).format(registro)
    assert '\x1b' not in logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE).format(registro)
