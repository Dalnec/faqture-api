"""Configuración de la aplicación leída desde config.ini."""

import configparser
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROVEEDOR_LEGACY = 'legacy'
PROVEEDOR_FAQTURE = 'faqture'
PROVEEDORES = (PROVEEDOR_LEGACY, PROVEEDOR_FAQTURE)


def _carpeta_base() -> Path:
    """Carpeta de trabajo: junto al .exe cuando está empaquetado, o la raíz del repo en desarrollo."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = _carpeta_base()
CONFIG_FILE = BASE_DIR / 'config.ini'


@dataclass(frozen=True)
class Config:
    # [BASE] conexión a PostgreSQL
    db_name: str
    db_user: str
    db_pass: str
    db_host: str
    db_port: str
    # [BACKUP]
    db_bk_name: str
    db_state: bool
    db_drive: bool
    db_time: str   # primera hora de backup (HH:MM o HH:MM:SS); la valida base/backup/backup.py
    db_time2: str  # segunda hora de backup
    # [MAIN] procesos habilitados
    state_doc: bool
    state_anul: bool
    state_ncredi: bool
    state_nventas: bool
    state_guia: bool
    # [MODELS]
    date_header: str
    # [APP]
    debug: bool = False
    # [API]
    api_ssl_verify: bool = False
    proveedor: str = PROVEEDOR_LEGACY
    # [BACKEND] monitoreo central (faqture_back)
    backend_url: str = ''
    poll_interval: int = 300
    # [CLIENT]
    client_name: str = ''
    # [GUI]
    dashboard: bool = True       # levantar el dashboard web (http://127.0.0.1:5555) con el servicio
    acceso_directo: bool = True  # (lo usa el instalador) acceso directo "Faqture Dashboard"


def _leer_texto(path: Path) -> str:
    """El instalador de Windows escribe config.ini en ANSI (cp1252); a mano suele ser UTF-8."""
    datos = path.read_bytes()
    try:
        return datos.decode('utf-8-sig')
    except UnicodeDecodeError:
        return datos.decode('cp1252')


def load_config(path: Path | str = CONFIG_FILE) -> Config:
    """Lee config.ini y devuelve un Config. Falla con un mensaje claro si falta algo."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f'config.ini no encontrado en {path}')

    # Acepta comentarios al final de la línea ('VALOR ; comentario'), como en el README.
    ini = configparser.ConfigParser(inline_comment_prefixes=(';',))
    ini.read_string(_leer_texto(path))

    proveedor = ini.get('API', 'PROVIDER', fallback=PROVEEDOR_LEGACY).strip().lower()
    if proveedor not in PROVEEDORES:
        raise ValueError(f"[API] PROVIDER='{proveedor}' no es válido. Opciones: {', '.join(PROVEEDORES)}")

    return Config(
        db_name=ini['BASE']['DB_NAME'],
        db_user=ini['BASE']['DB_USER'],
        db_pass=ini['BASE']['DB_PASS'],
        db_host=ini['BASE']['DB_HOST'],
        db_port=ini['BASE']['DB_PORT'],
        db_bk_name=ini['BACKUP']['BU_NAME'],
        db_state=ini.getboolean('BACKUP', 'BU_STATE'),
        db_drive=ini.getboolean('BACKUP', 'BU_DRIVE'),
        db_time=ini['BACKUP']['BU_TIME'],
        db_time2=ini['BACKUP']['BU_TIME2'],
        state_doc=ini.getboolean('MAIN', 'M_DOC'),
        state_anul=ini.getboolean('MAIN', 'M_ANUL'),
        state_ncredi=ini.getboolean('MAIN', 'M_NCREDI'),
        state_nventas=ini.getboolean('MAIN', 'M_NVENTAS'),
        state_guia=ini.getboolean('MAIN', 'M_GUIA'),
        date_header=ini['MODELS']['DATE_HEADER'],
        debug=ini.getboolean('APP', 'DEBUG', fallback=False),
        api_ssl_verify=ini.getboolean('API', 'SSL_VERIFY', fallback=False),
        proveedor=proveedor,
        backend_url=ini.get('BACKEND', 'BACKEND_URL', fallback='').strip().rstrip('/'),
        poll_interval=ini.getint('BACKEND', 'POLL_INTERVAL', fallback=300),
        client_name=ini.get('CLIENT', 'CLIENT_NAME', fallback=''),
        dashboard=ini.getboolean('GUI', 'DASHBOARD', fallback=True),
        acceso_directo=ini.getboolean('GUI', 'SHORTCUT', fallback=True),
    )


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Config global, cargada la primera vez que se pide (no al importar el módulo)."""
    return load_config()
