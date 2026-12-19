"""Copia remota del backup en el Google Drive de TSI, sin credenciales de Google en esta PC.

El sistema del cliente (según [API] PROVIDER) comprueba el permiso y entrega una URL temporal que
solo sirve para subir ese archivo; el archivo va directo a Google. Contrato común:

    POST <base>/subida     {client_id, client_name, horario, nombre, tamano}
        200 {url} | 202 pendiente de aprobación | 403 sin permiso
    POST <base>/confirmar  {client_id, horario, tamano, md5}
        200 el archivo en Drive coincide | 409 no coincide

El archivo no se divide: los tramos de TRAMO bytes son solo de red, para reanudar tras un corte.
"""

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from base.comercial.db import CredencialesApi, leer_credenciales_api
from client_id import get_client_id, get_client_key
from config import PROVEEDOR_FAQTURE, Config
from logger import get_logger

log = get_logger()

TRAMO = 8 * 1024 * 1024  # Google exige múltiplos de 256 KiB
TIMEOUT_SISTEMA = 60
TIMEOUT_TRAMO = 300
REINTENTOS_TRAMO = 5
REINTENTOS_CONFIRMAR = 3


class ErrorSubida(Exception):
    """La subida falló; se puede reintentar más tarde."""


class SinPermiso(ErrorSubida):
    """El sistema no autoriza a esta instalación (revocada, clave distinta, token sin permiso)."""


class PendienteAprobacion(Exception):
    """TSI todavía no aprueba esta instalación. No es un error."""


class SinDestino(Exception):
    """Falta configurar a quién pedir la subida."""


@dataclass(frozen=True)
class Destino:
    base: str
    cabeceras: dict[str, str]


def destino_desde_config(
    config: Config, leer_credenciales: Callable[[], CredencialesApi | None] = leer_credenciales_api,
) -> Destino:
    """Cada cliente pide permiso a su propio sistema."""
    if config.proveedor == PROVEEDOR_FAQTURE:
        credenciales = leer_credenciales()
        if not credenciales or not credenciales.url or not credenciales.token:
            raise SinDestino('comercial.empresa no tiene efactur_url/efactur_empresa')
        return Destino(f"{credenciales.url.rstrip('/')}/client-backups",
                       {'Authorization': f'Bearer {credenciales.token}'})
    if not config.backend_url:
        raise SinDestino('[BACKEND] BACKEND_URL está vacío')
    return Destino(f'{config.backend_url}/api/faqture-backups', {'X-Client-Key': get_client_key()})


@dataclass(frozen=True)
class _Sesion:
    horario: int
    md5: str
    url: str


class Subidor:
    def __init__(self, config: Config, http: Any = None,
                 obtener_destino: Callable[[Config], Destino] = destino_desde_config,
                 dormir: Callable[[float], Any] = time.sleep):
        self.config = config
        self._http = http or requests.Session()
        self._obtener_destino = obtener_destino
        self._dormir = dormir
        self._sesion: _Sesion | None = None  # subida a medias, para continuarla en el próximo intento

    def subir(self, archivo: Path, horario: int) -> None:
        """Sube el archivo y verifica que Drive lo recibió completo. Lanza excepción si no."""
        destino = self._obtener_destino(self.config)
        tamano, md5 = archivo.stat().st_size, _md5(archivo)

        inicio = 0
        if self._sesion and (self._sesion.horario, self._sesion.md5) == (horario, md5):
            inicio = self._avance(self._sesion.url, tamano)
        else:
            self._sesion = None
        if self._sesion is None or inicio is None:
            self._sesion = _Sesion(horario, md5, self._pedir_url(destino, archivo.name, horario, tamano))
            inicio = 0

        self._enviar_tramos(self._sesion.url, archivo, inicio, tamano)
        self._sesion = None
        self._confirmar(destino, horario, tamano, md5)

    # ------------------------------------------------------------------ sistema del cliente

    def _pedir_url(self, destino: Destino, nombre: str, horario: int, tamano: int) -> str:
        respuesta = self._post(destino, 'subida', {
            'client_id': get_client_id(), 'client_name': self.config.client_name,
            'horario': horario, 'nombre': nombre, 'tamano': tamano,
        })
        if respuesta.status_code == 202:
            raise PendienteAprobacion()
        _exigir_ok(respuesta)
        url = _json(respuesta).get('url') or ''
        partes = urlparse(url)
        # Se va a enviar la BD completa a esta dirección: solo a Google y cifrado.
        if partes.scheme != 'https' or not (partes.hostname or '').endswith('.googleapis.com'):
            raise ErrorSubida('El servidor no devolvió una URL de subida de Google')
        return url

    def _confirmar(self, destino: Destino, horario: int, tamano: int, md5: str) -> None:
        datos = {'client_id': get_client_id(), 'horario': horario, 'tamano': tamano, 'md5': md5}
        for intento in range(1, REINTENTOS_CONFIRMAR + 1):
            try:
                respuesta = self._post(destino, 'confirmar', datos)
                if respuesta.status_code < 500:
                    break
            except ErrorSubida:
                if intento == REINTENTOS_CONFIRMAR:
                    raise
            if intento < REINTENTOS_CONFIRMAR:
                self._dormir(2 ** intento)
        if respuesta.status_code == 202:
            raise PendienteAprobacion()
        _exigir_ok(respuesta)

    def _post(self, destino: Destino, ruta: str, datos: dict[str, Any]):
        try:
            return self._http.post(f'{destino.base}/{ruta}', json=datos, headers=destino.cabeceras,
                                   timeout=TIMEOUT_SISTEMA, allow_redirects=False)
        except requests.RequestException as e:
            raise ErrorSubida(f'Sin conexión con {urlparse(destino.base).hostname}: {type(e).__name__}') from e

    # ------------------------------------------------------------------ Google Drive

    def _enviar_tramos(self, url: str, archivo: Path, inicio: int, tamano: int) -> None:
        fallos = 0
        with open(archivo, 'rb') as f:
            while inicio < tamano:
                f.seek(inicio)
                datos = f.read(TRAMO)
                siguiente = self._put(url, datos, f'bytes {inicio}-{inicio + len(datos) - 1}/{tamano}', tamano)
                if siguiente is None or siguiente <= inicio:
                    fallos += 1
                    if fallos > REINTENTOS_TRAMO:
                        raise ErrorSubida(f'La subida a Drive se cortó en {inicio} de {tamano} bytes')
                    self._dormir(2 ** fallos)
                    siguiente = self._avance(url, tamano, desde=inicio)
                    if siguiente is None:
                        self._sesion = None
                        raise ErrorSubida('La URL de subida venció')
                else:
                    fallos = 0
                inicio = siguiente

    def _avance(self, url: str, tamano: int, desde: int = 0) -> int | None:
        """Bytes que Google ya tiene; None si la sesión venció. Sin respuesta, devuelve `desde`."""
        try:
            respuesta = self._http.put(url, data=b'', headers={'Content-Range': f'bytes */{tamano}'},
                                       timeout=TIMEOUT_SISTEMA, allow_redirects=False)
        except requests.RequestException:
            return desde
        if respuesta.status_code in (404, 410):
            return None
        recibido = _bytes_recibidos(respuesta, tamano)
        return desde if recibido is None else recibido

    def _put(self, url: str, datos: bytes, rango: str, tamano: int) -> int | None:
        """Envía un tramo. Devuelve cuánto tiene Google, o None si hay que consultar el avance."""
        try:
            respuesta = self._http.put(url, data=datos, headers={'Content-Range': rango},
                                       timeout=TIMEOUT_TRAMO, allow_redirects=False)
        except requests.RequestException:
            return None
        recibido = _bytes_recibidos(respuesta, tamano)
        if recibido is None and respuesta.status_code < 500 and respuesta.status_code not in (404, 408, 410, 429):
            self._sesion = None
            raise ErrorSubida(f'Google Drive rechazó la subida (HTTP {respuesta.status_code}): {respuesta.text[:200]}')
        return recibido


def _bytes_recibidos(respuesta, tamano: int) -> int | None:
    if respuesta.status_code in (200, 201):
        return tamano
    if respuesta.status_code == 308:  # incompleta: 'Range: bytes=0-N', o sin cabecera si no llegó nada
        rango = re.search(r'-(\d+)$', respuesta.headers.get('Range', ''))
        return int(rango.group(1)) + 1 if rango else 0
    return None


def _exigir_ok(respuesta) -> None:
    if respuesta.status_code in (200, 201):
        return
    cuerpo = _json(respuesta)
    mensaje = cuerpo.get('message') or cuerpo.get('error') or f'HTTP {respuesta.status_code}'
    if respuesta.status_code in (401, 403):
        raise SinPermiso(str(mensaje))
    raise ErrorSubida(f'HTTP {respuesta.status_code}: {mensaje}')


def _json(respuesta) -> dict[str, Any]:
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return {}
    return cuerpo if isinstance(cuerpo, dict) else {}


def _md5(archivo: Path) -> str:
    """MD5 porque es la suma que publica Google Drive (md5Checksum); no se usa como seguridad."""
    with open(archivo, 'rb') as f:
        return hashlib.file_digest(f, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
