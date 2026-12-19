"""Subida a Drive contra un servidor falso que se comporta como el sistema del cliente y Google."""

import hashlib
import re

import pytest
import requests

from base.backup import subida as sb
from base.comercial.db import CredencialesApi
from tests.test_procesos import _config

URL = 'https://www.googleapis.com/upload/drive/v3/files?upload_id=1'


class Respuesta:
    def __init__(self, status, cuerpo=None, headers=None):
        self.status_code, self._cuerpo, self.headers, self.text = status, cuerpo, headers or {}, str(cuerpo)

    def json(self):
        if self._cuerpo is None:
            raise ValueError
        return self._cuerpo


class Nube:
    def __init__(self):
        self.recibido = b''
        self.posts, self.puts = [], []
        self.permiso = Respuesta(200, {'url': URL})
        self.cortes = {}      # nº de PUT -> excepción o Respuesta
        self.confirmar = None
        self.vencida = False

    def post(self, url, json, headers, **kw):
        self.posts.append((url, json, headers))
        if url.endswith('/subida'):
            if self.permiso.status_code == 200:
                self.recibido, self.vencida = b'', False
            return self.permiso
        if self.confirmar:
            return self.confirmar.pop(0)
        ok = json['md5'] == hashlib.md5(self.recibido).hexdigest() and json['tamano'] == len(self.recibido)
        return Respuesta(200 if ok else 409, {'message': 'no coincide'})

    def put(self, url, data, headers, allow_redirects, **kw):
        assert allow_redirects is False  # requests seguiría un 308 como redirección
        self.puts.append(headers['Content-Range'])
        corte = self.cortes.get(len(self.puts))
        if isinstance(corte, Exception):
            raise corte
        if corte:
            return corte
        if self.vencida:
            return Respuesta(404)
        rango = re.fullmatch(r'bytes (?:\*|(\d+)-(\d+))/(\d+)', headers['Content-Range'])
        if rango.group(1):
            assert int(rango.group(1)) == len(self.recibido)
            self.recibido += data
        if len(self.recibido) == int(rango.group(3)):
            return Respuesta(200, {'id': 'f1'})
        return Respuesta(308, headers={'Range': f'bytes=0-{len(self.recibido) - 1}'} if self.recibido else {})


@pytest.fixture
def archivo(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, 'TRAMO', 10)
    monkeypatch.setattr(sb, 'get_client_id', lambda: 'cid')
    ruta = tmp_path / 'bk_1.backup.gz'
    ruta.write_bytes(bytes(range(35)))
    return ruta


def _subidor(nube):
    return sb.Subidor(_config(client_name='Botica'), http=nube, dormir=lambda s: None,
                      obtener_destino=lambda c: sb.Destino('https://panel/x', {'X-Client-Key': 'k'}))


def test_sube_en_tramos_un_solo_archivo_y_confirma(archivo):
    nube = Nube()
    _subidor(nube).subir(archivo, 1)
    assert nube.recibido == archivo.read_bytes()
    assert nube.puts == ['bytes 0-9/35', 'bytes 10-19/35', 'bytes 20-29/35', 'bytes 30-34/35']
    assert [p[0].rsplit('/')[-1] for p in nube.posts] == ['subida', 'confirmar']
    assert nube.posts[0][1] == {'client_id': 'cid', 'client_name': 'Botica', 'horario': 1,
                                'nombre': 'bk_1.backup.gz', 'tamano': 35}


def test_archivo_pequeno_va_en_un_tramo(archivo):
    archivo.write_bytes(b'1234')
    nube = Nube()
    _subidor(nube).subir(archivo, 1)
    assert nube.puts == ['bytes 0-3/4']


@pytest.mark.parametrize('corte', [requests.ConnectionError(), Respuesta(503)])
def test_continua_tras_un_corte(archivo, corte):
    nube = Nube()
    nube.cortes = {3: corte}
    _subidor(nube).subir(archivo, 1)
    assert nube.puts[3] == 'bytes */35' and nube.puts[4] == 'bytes 20-29/35'
    assert nube.recibido == archivo.read_bytes()


def test_corte_largo_continua_en_el_siguiente_intento(archivo):
    nube = Nube()
    nube.cortes = {n: requests.ConnectionError() for n in range(3, 40)}
    subidor = _subidor(nube)
    with pytest.raises(sb.ErrorSubida):
        subidor.subir(archivo, 1)
    nube.cortes = {}
    enviados = len(nube.puts)
    subidor.subir(archivo, 1)
    assert nube.puts[enviados:enviados + 2] == ['bytes */35', 'bytes 20-29/35']
    assert sum(p[0].endswith('/subida') for p in nube.posts) == 1


def test_sesion_vencida_pide_otra_url(archivo):
    nube = Nube()
    nube.cortes = {n: requests.ConnectionError() for n in range(3, 40)}
    subidor = _subidor(nube)
    with pytest.raises(sb.ErrorSubida):
        subidor.subir(archivo, 1)
    nube.cortes, nube.vencida = {}, True
    subidor.subir(archivo, 1)
    assert nube.recibido == archivo.read_bytes()


def test_otro_backup_no_continua_la_sesion_anterior(archivo):
    nube = Nube()
    nube.cortes = {n: requests.ConnectionError() for n in range(3, 40)}
    subidor = _subidor(nube)
    with pytest.raises(sb.ErrorSubida):
        subidor.subir(archivo, 1)
    nube.cortes = {}
    archivo.write_bytes(b'backup mas nuevo')
    subidor.subir(archivo, 1)
    assert nube.recibido == b'backup mas nuevo'


@pytest.mark.parametrize('respuesta, error', [
    (Respuesta(202, {'estado': 'PENDIENTE'}), sb.PendienteAprobacion),
    (Respuesta(403, {'message': 'Token sin permisos requeridos: backups:write'}), sb.SinPermiso),
    (Respuesta(401, {'message': 'Token invalido'}), sb.SinPermiso),
    (Respuesta(503), sb.ErrorSubida),
    (Respuesta(200, {'url': 'https://malo.example.com/x'}), sb.ErrorSubida),
    (Respuesta(200, {'url': 'http://www.googleapis.com/x'}), sb.ErrorSubida),
    (Respuesta(200, {'url': 'https://googleapis.com.malo.com/x'}), sb.ErrorSubida),
])
def test_sin_url_valida_no_envia_la_bd(archivo, respuesta, error):
    nube = Nube()
    nube.permiso = respuesta
    with pytest.raises(error):
        _subidor(nube).subir(archivo, 1)
    assert nube.puts == []


def test_google_rechaza_sin_reintentar(archivo):
    nube = Nube()
    nube.cortes = {1: Respuesta(403, {'error': 'storageQuotaExceeded'})}
    with pytest.raises(sb.ErrorSubida, match='storageQuotaExceeded'):
        _subidor(nube).subir(archivo, 1)
    assert len(nube.puts) == 1


def test_confirmacion_que_no_coincide_es_error(archivo):
    nube = Nube()
    nube.confirmar = [Respuesta(409, {'message': 'no coincide'})]
    with pytest.raises(sb.ErrorSubida, match='no coincide'):
        _subidor(nube).subir(archivo, 1)


def test_confirmacion_reintenta_si_el_servidor_falla(archivo):
    nube = Nube()
    nube.confirmar = [Respuesta(502), Respuesta(200, {})]
    _subidor(nube).subir(archivo, 1)


def test_destino_por_proveedor(monkeypatch):
    monkeypatch.setattr(sb, 'get_client_key', lambda: 'clave')
    legacy = sb.destino_desde_config(_config(backend_url='https://panel'))
    assert legacy == sb.Destino('https://panel/api/faqture-backups', {'X-Client-Key': 'clave'})
    nuevo = sb.destino_desde_config(_config(proveedor='faqture'),
                                    lambda: CredencialesApi('stk_1', 'https://demo.faqture.com/api/'))
    assert nuevo == sb.Destino('https://demo.faqture.com/api/client-backups', {'Authorization': 'Bearer stk_1'})


def test_sin_destino():
    with pytest.raises(sb.SinDestino):
        sb.destino_desde_config(_config(backend_url=''))
    with pytest.raises(sb.SinDestino):
        sb.destino_desde_config(_config(proveedor='faqture'), lambda: None)
