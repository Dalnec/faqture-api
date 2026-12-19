"""Clave del dashboard: protege las acciones y los logs.

Ver el estado es libre; cambiar credenciales, reenviar, pausar, respaldar o leer logs pide la clave
que el instalador define por PC (o `faqture.exe --clave`). En config.ini solo queda su hash scrypt
([GUI] CLAVE_HASH). Sin clave definida esas acciones quedan bloqueadas.

Además, cualquier POST/PUT exige el token CSRF de la sesión y un Origin local: así una página web
abierta en la PC no puede disparar acciones en http://127.0.0.1:5555.
"""

import configparser
import getpass
import hashlib
import hmac
import re
import secrets
import threading
import time
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, redirect, request, session, url_for

from config import CONFIG_FILE, _leer_texto

SECCION, OPCION = 'GUI', 'CLAVE_HASH'
LARGO_MINIMO = 6
SESION_SEGUNDOS = 15 * 60
INTENTOS_MAXIMOS = 5
BLOQUEO_SEGUNDOS = 5 * 60
HOSTS_LOCALES = {'127.0.0.1', 'localhost'}
METODOS_SEGUROS = {'GET', 'HEAD', 'OPTIONS'}
_N, _R, _P = 2 ** 14, 8, 1

SIN_CLAVE = 'Esta PC no tiene clave del dashboard. Defínala como administrador con: faqture.exe --clave'


# ---------------------------------------------------------------- hash

def generar_hash(clave: str) -> str:
    sal = secrets.token_bytes(16)
    derivada = hashlib.scrypt(clave.encode('utf-8'), salt=sal, n=_N, r=_R, p=_P, dklen=32)
    return f'scrypt${_N}${_R}${_P}${sal.hex()}${derivada.hex()}'


def verificar(clave: str, guardado: str) -> bool:
    try:
        nombre, n, r, p, sal, esperado = guardado.split('$')
        if nombre != 'scrypt':
            return False
        derivada = hashlib.scrypt(clave.encode('utf-8'), salt=bytes.fromhex(sal),
                                  n=int(n), r=int(r), p=int(p), dklen=len(esperado) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derivada.hex(), esperado)


def leer_hash(path: Path | str = CONFIG_FILE) -> str:
    """Se lee en cada uso: `--clave` cambia la clave sin reiniciar el servicio."""
    try:
        ini = configparser.ConfigParser(inline_comment_prefixes=(';',))
        ini.read_string(_leer_texto(Path(path)))
        return ini.get(SECCION, OPCION, fallback='').strip()
    except (OSError, configparser.Error):
        return ''


def guardar_hash(valor: str, path: Path | str = CONFIG_FILE) -> None:
    """Escribe [GUI] CLAVE_HASH sin tocar el resto de config.ini (comentarios y codificación)."""
    path = Path(path)
    datos = path.read_bytes()
    bom = datos.startswith(b'\xef\xbb\xbf')
    try:
        texto, codificacion = datos.decode('utf-8-sig'), 'utf-8'
    except UnicodeDecodeError:
        texto, codificacion = datos.decode('cp1252'), 'cp1252'
    salto = '\r\n' if '\r\n' in texto else '\n'
    nuevo = escribir_opcion(texto.splitlines(), SECCION, OPCION, valor)
    salida = salto.join(nuevo) + salto
    path.write_bytes((b'\xef\xbb\xbf' if bom else b'') + salida.encode(codificacion))


def escribir_opcion(lineas: list[str], seccion: str, clave: str, valor: str) -> list[str]:
    lineas = list(lineas)
    cabecera = re.compile(r'^\s*\[\s*' + re.escape(seccion) + r'\s*\]\s*$', re.IGNORECASE)
    opcion = re.compile(r'^\s*' + re.escape(clave) + r'\s*[=:]', re.IGNORECASE)
    linea = f'{clave} = {valor}'
    inicio = next((i for i, texto in enumerate(lineas) if cabecera.match(texto)), None)
    if inicio is None:
        while lineas and not lineas[-1].strip():
            lineas.pop()
        return lineas + ['', f'[{seccion}]', linea]
    fin = next((i for i in range(inicio + 1, len(lineas)) if lineas[i].lstrip().startswith('[')), len(lineas))
    for i in range(inicio + 1, fin):
        if opcion.match(lineas[i]):
            lineas[i] = linea
            return lineas
    ultima = max((i for i in range(inicio, fin) if lineas[i].strip()), default=inicio)
    lineas.insert(ultima + 1, linea)
    return lineas


# ---------------------------------------------------------------- intentos

class Guardia:
    """Tras INTENTOS_MAXIMOS claves erradas, bloquea el ingreso BLOQUEO_SEGUNDOS."""

    def __init__(self, reloj=time.monotonic):
        self._reloj = reloj
        self._fallos = 0
        self._bloqueado_hasta = 0.0
        self._lock = threading.Lock()

    def segundos_bloqueado(self) -> int:
        with self._lock:
            return max(0, int(self._bloqueado_hasta - self._reloj() + 0.999))

    def intentar(self, clave: str, guardado: str) -> tuple[bool, str]:
        if not guardado:
            return False, SIN_CLAVE
        espera = self.segundos_bloqueado()
        if espera:
            return False, f'Demasiados intentos. Espere {-(-espera // 60)} min.'
        if verificar(clave, guardado):
            with self._lock:
                self._fallos = 0
            return True, ''
        with self._lock:
            self._fallos += 1
            if self._fallos >= INTENTOS_MAXIMOS:
                self._fallos = 0
                self._bloqueado_hasta = self._reloj() + BLOQUEO_SEGUNDOS
                return False, f'Clave incorrecta. Ingreso bloqueado {BLOQUEO_SEGUNDOS // 60} min.'
            return False, f'Clave incorrecta ({INTENTOS_MAXIMOS - self._fallos} intentos más).'


guardia = Guardia()


# ---------------------------------------------------------------- Flask

def instalar(app: Flask, ruta_config: Path | str | None = None) -> None:
    """Sesión firmada con un secreto nuevo en cada arranque: reiniciar el servicio cierra las sesiones."""
    app.secret_key = secrets.token_bytes(32)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict',
                      SESSION_COOKIE_NAME='faqture_sesion')
    app.config['CLAVE_CONFIG'] = ruta_config
    app.before_request(_revisar_peticion)
    app.context_processor(lambda: {'csrf_token': token_csrf, 'autenticado': autenticado(),
                                   'clave_definida': bool(_hash_actual())})


def _hash_actual() -> str:
    from flask import current_app
    ruta = current_app.config.get('CLAVE_CONFIG')
    return leer_hash(ruta) if ruta else leer_hash()


def _huella(guardado: str) -> str:
    return guardado[-12:]


def token_csrf() -> str:
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def autenticado() -> bool:
    guardado = _hash_actual()
    marca = session.get('auth')
    if not guardado or not marca or session.get('auth_clave') != _huella(guardado):
        return False
    return time.time() - marca < SESION_SEGUNDOS


def iniciar_sesion(clave: str) -> tuple[bool, str]:
    guardado = _hash_actual()
    ok, mensaje = guardia.intentar(clave, guardado)
    if ok:
        session['auth'] = time.time()
        session['auth_clave'] = _huella(guardado)
        session['csrf'] = secrets.token_urlsafe(32)  # nuevo token al cambiar de privilegio
    return ok, mensaje


def cerrar_sesion() -> None:
    session.pop('auth', None)
    session.pop('auth_clave', None)


def _host_local(valor: str | None) -> bool:
    if not valor:
        return False
    return (urlsplit(f'//{valor}').hostname or '') in HOSTS_LOCALES


def _revisar_peticion():
    # Host local siempre: evita que otra web lea el dashboard con DNS rebinding.
    if not _host_local(request.host):
        abort(400)
    if request.method in METODOS_SEGUROS:
        return None
    origen = request.headers.get('Origin')
    if origen and (urlsplit(origen).netloc != request.host or not _host_local(urlsplit(origen).netloc)):
        return _rechazo('Origen no permitido', 403)
    enviado = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
    if not session.get('csrf') or not hmac.compare_digest(enviado, session['csrf']):
        return _rechazo('La página venció. Recárguela e intente de nuevo.', 403)
    return None


def _quiere_json() -> bool:
    return request.path.startswith('/api/') or request.is_json


def _rechazo(mensaje: str, codigo: int):
    if _quiere_json():
        return jsonify({'error': mensaje}), codigo
    return mensaje, codigo


def requiere_clave(vista):
    """Pide la clave; cada uso dentro de los 15 min renueva la sesión."""
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if not _hash_actual():
            if _quiere_json():
                return jsonify({'error': SIN_CLAVE, 'sin_clave': True}), 403
            return redirect(url_for('acceso', siguiente=request.full_path.rstrip('?')))
        if not autenticado():
            if _quiere_json():
                return jsonify({'error': 'Ingrese la clave del dashboard', 'requiere_clave': True}), 401
            return redirect(url_for('acceso', siguiente=request.full_path.rstrip('?')))
        session['auth'] = time.time()
        return vista(*args, **kwargs)
    return envoltura


def destino_seguro(siguiente: str | None) -> str:
    """Solo rutas internas: /algo, nunca //otro-sitio ni http://."""
    if siguiente and siguiente.startswith('/') and not siguiente.startswith('//') and '\\' not in siguiente:
        return siguiente
    return '/'


# ---------------------------------------------------------------- línea de comandos

def comando_clave(argv: list[str], ruta: Path | str = CONFIG_FILE) -> int:
    """faqture.exe --clave (la pide dos veces) o --clave-desde <archivo> (la usa el instalador)."""
    try:
        if '--clave-desde' in argv:
            indice = argv.index('--clave-desde')
            if indice + 1 >= len(argv):
                print('Uso: faqture.exe --clave-desde <archivo>')
                return 2
            clave = Path(argv[indice + 1]).read_text(encoding='utf-8-sig').strip('\r\n')
        else:
            clave = getpass.getpass('Nueva clave del dashboard: ')
            if clave != getpass.getpass('Repita la clave: '):
                print('Las claves no coinciden. No se cambió nada.')
                return 1
    except (OSError, EOFError, KeyboardInterrupt) as e:
        print(f'No se pudo leer la clave: {e}')
        return 1
    if len(clave) < LARGO_MINIMO:
        print(f'La clave debe tener al menos {LARGO_MINIMO} caracteres. No se cambió nada.')
        return 1
    try:
        guardar_hash(generar_hash(clave), ruta)
    except PermissionError:
        print('Sin permiso para escribir config.ini: ejecute la consola como administrador.')
        return 1
    except OSError as e:
        print(f'No se pudo guardar en {ruta}: {e}')
        return 1
    print('Clave del dashboard guardada. Las sesiones abiertas deberán ingresar la nueva clave.')
    return 0

