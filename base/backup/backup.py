"""Backup diario de la BD: pg_dump -> gzip -> Google Drive (opcional)."""

import gzip
import os
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from config import BASE_DIR, Config, get_config
from logger import get_logger

log = get_logger()

_drive_client = None
_drive_lock = threading.Lock()


def esta_en_ventana(config: Config, ahora: datetime | None = None) -> bool:
    """True si la hora actual está entre BU_TIME y BU_TIME2."""
    hora = (ahora or datetime.now()).strftime('%H:%M:%S')
    return config.db_time <= hora <= config.db_time2


def backup(config: Config | None = None) -> None:
    """Crea el backup si aún no se hizo hoy."""
    config = config or get_config()
    archivo_backup, archivo_comprimido = _rutas(config)
    if _es_de_hoy(archivo_comprimido):
        log.debug('[BACKUP] Ya existe el backup de hoy')
        return

    log.info('[BACKUP] Creando backup de la base de datos...')
    _run_pg_dump(config, archivo_backup)
    _comprimir(archivo_backup, archivo_comprimido)
    if config.db_drive:
        _subir_a_drive(archivo_comprimido)
    log.info(f'[BACKUP] Backup completado: {archivo_comprimido}')


def _rutas(config: Config) -> tuple[Path, Path]:
    archivo_backup = BASE_DIR / f'{config.db_bk_name}.backup'
    return archivo_backup, archivo_backup.with_name(archivo_backup.name + '.gz')


def _es_de_hoy(archivo: Path) -> bool:
    if not archivo.exists():
        return False
    return datetime.fromtimestamp(archivo.stat().st_mtime).date() == datetime.now().date()


def _run_pg_dump(config: Config, destino: Path) -> None:
    env = os.environ.copy()
    env['PGPASSWORD'] = config.db_pass  # nunca por línea de comandos
    comando = [
        'pg_dump',
        '-h', config.db_host,
        '-p', str(config.db_port),
        '-U', config.db_user,
        '-d', config.db_name,
        '-F', 't',
        '-f', str(destino),
    ]
    subprocess.run(comando, env=env, check=True)


def _comprimir(origen: Path, destino: Path) -> None:
    with open(origen, 'rb') as f_in, gzip.open(destino, 'wb') as f_out:
        shutil.copyfileobj(f_in, f_out)
    origen.unlink()


def _subir_a_drive(archivo: Path) -> None:
    global _drive_client
    with _drive_lock:
        if _drive_client is None:
            from base.backup.send_drive import DriveClient  # import diferido: librerías de Google pesadas
            _drive_client = DriveClient()
    _drive_client.upload_or_update(
        filename=archivo.name,
        filepath=str(archivo),
        mimetype='application/gzip',
    )
