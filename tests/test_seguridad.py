"""Clave del dashboard: hash, sesión, CSRF, bloqueo y comando --clave."""
import time

import pytest

from gui import seguridad
from gui.seguridad import Guardia, escribir_opcion, generar_hash, guardar_hash, leer_hash, verificar


def test_hash_verifica_y_no_guarda_la_clave():
    valor = generar_hash('secreta1')
    assert 'secreta1' not in valor
    assert verificar('secreta1', valor)
    assert not verificar('secreta2', valor)
    assert not verificar('secreta1', 'basura')
    assert generar_hash('secreta1') != valor  # sal distinta


def test_escribir_opcion_agrega_y_reemplaza():
    lineas = ['[GUI]', 'DASHBOARD = True', '', '[BACKEND]', 'BACKEND_URL =']
    con_clave = escribir_opcion(lineas, 'GUI', 'CLAVE_HASH', 'a')
    assert con_clave == ['[GUI]', 'DASHBOARD = True', 'CLAVE_HASH = a', '', '[BACKEND]', 'BACKEND_URL =']
    assert escribir_opcion(con_clave, 'GUI', 'CLAVE_HASH', 'b')[2] == 'CLAVE_HASH = b'
    assert escribir_opcion(['[BASE]', 'X = 1', ''], 'GUI', 'CLAVE_HASH', 'c') == ['[BASE]', 'X = 1', '', '[GUI]', 'CLAVE_HASH = c']


def test_guardar_hash_conserva_comentarios_crlf_y_cp1252(tmp_path):
    ini = tmp_path / 'config.ini'
    ini.write_bytes('; Configuración\r\n[CLIENT]\r\nCLIENT_NAME = Panadería\r\n[GUI]\r\nDASHBOARD = True\r\n'.encode('cp1252'))
    guardar_hash('scrypt$x', ini)
    datos = ini.read_bytes()
    assert datos.decode('cp1252') == ('; Configuración\r\n[CLIENT]\r\nCLIENT_NAME = Panadería\r\n[GUI]\r\n'
                                      'DASHBOARD = True\r\nCLAVE_HASH = scrypt$x\r\n')
    assert leer_hash(ini) == 'scrypt$x'


def test_leer_hash_sin_archivo(tmp_path):
    assert leer_hash(tmp_path / 'no.ini') == ''


def test_bloqueo_tras_cinco_intentos():
    reloj = [0.0]
    guardia = Guardia(reloj=lambda: reloj[0])
    valor = generar_hash('correcta')
    for _ in range(4):
        assert guardia.intentar('mala', valor)[0] is False
    ok, mensaje = guardia.intentar('mala', valor)
    assert not ok and 'bloqueado' in mensaje
    assert guardia.intentar('correcta', valor) == (False, 'Demasiados intentos. Espere 5 min.')
    reloj[0] += seguridad.BLOQUEO_SEGUNDOS
    assert guardia.intentar('correcta', valor) == (True, '')


def test_sin_clave_definida_no_entra():
    assert Guardia().intentar('lo-que-sea', '')[1] == seguridad.SIN_CLAVE


@pytest.mark.parametrize('siguiente, esperado', [
    ('/logs', '/logs'), ('/documents?estado=ERROR', '/documents?estado=ERROR'),
    ('//evil.com', '/'), ('https://evil.com', '/'), ('/\\evil.com', '/'), (None, '/'),
])
def test_destino_seguro(siguiente, esperado):
    assert seguridad.destino_seguro(siguiente) == esperado


def test_comando_clave_desde_archivo(tmp_path, capsys):
    ini = tmp_path / 'config.ini'
    ini.write_text('[GUI]\nDASHBOARD = True\n')
    archivo = tmp_path / 'clave.txt'
    archivo.write_text('\ufeffclave-del-tecnico\r\n', encoding='utf-8')
    assert seguridad.comando_clave(['faqture.exe', '--clave-desde', str(archivo)], ini) == 0
    assert verificar('clave-del-tecnico', leer_hash(ini))


def test_comando_clave_corta_no_cambia_nada(tmp_path):
    ini = tmp_path / 'config.ini'
    ini.write_text('[GUI]\n')
    archivo = tmp_path / 'clave.txt'
    archivo.write_text('123')
    assert seguridad.comando_clave(['x', '--clave-desde', str(archivo)], ini) == 1
    assert leer_hash(ini) == ''


def test_comando_clave_interactivo_exige_repetir(tmp_path, monkeypatch):
    ini = tmp_path / 'config.ini'
    ini.write_text('[GUI]\n')
    respuestas = iter(['clave-uno', 'clave-dos'])
    monkeypatch.setattr(seguridad.getpass, 'getpass', lambda _: next(respuestas))
    assert seguridad.comando_clave(['x', '--clave'], ini) == 1
    assert leer_hash(ini) == ''
