"""Backup local de la BD a dos horas fijas: pg_dump -> gzip -> BU_NAME_<n>.backup.gz.

BU_TIME y BU_TIME2 son horas de backup (no una ventana). Se conserva una copia por horario, que se
sobrescribe cada día. Cuándo toca lo decide servicio.py; la copia remota la hace subida.py.
"""

import gzip
import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from config import BASE_DIR, Config, get_config
from logger import get_logger

log = get_logger()

# Antes BU_TIME/BU_TIME2 eran una ventana y este par significaba "a cualquier hora". Las instalaciones
# antiguas lo conservan al actualizarse; como horas exactas daría dos backups seguidos a medianoche.
VENTANA_ANTIGUA = (time(0, 0), time(23, 59))
HORAS_POR_DEFECTO = (time(10, 50), time(17, 30))


@dataclass(frozen=True)
class Horario:
    numero: int  # 1: BU_TIME, 2: BU_TIME2
    hora: time


def horarios(config: Config) -> list[Horario]:
    """Horas de backup configuradas. ValueError si alguna no es HH:MM o HH:MM:SS."""
    horas = (_leer_hora('BU_TIME', config.db_time), _leer_hora('BU_TIME2', config.db_time2))
    if horas == VENTANA_ANTIGUA:
        horas = HORAS_POR_DEFECTO
    if horas[0] == horas[1]:
        return [Horario(1, horas[0])]
    return [Horario(1, horas[0]), Horario(2, horas[1])]


def _leer_hora(clave: str, texto: str) -> time:
    for formato in ('%H:%M:%S', '%H:%M'):
        try:
            return datetime.strptime(texto.strip(), formato).time()
        except ValueError:
            continue
    raise ValueError(f"[BACKUP] {clave}='{texto}' no es una hora válida (use HH:MM, por ejemplo 10:50)")


def ultimo_vencido(lista: list[Horario], ahora: datetime) -> tuple[Horario, datetime]:
    """El horario cumplido más reciente, de hoy o de ayer."""
    momentos = [
        (horario, datetime.combine(ahora.date() - timedelta(days=dias), horario.hora))
        for horario in lista for dias in (0, 1)
    ]
    return max((m for m in momentos if m[1] <= ahora), key=lambda m: m[1])


def proximo(lista: list[Horario], ahora: datetime) -> datetime:
    """Momento del siguiente backup programado."""
    momentos = [
        datetime.combine(ahora.date() + timedelta(days=dias), horario.hora)
        for horario in lista for dias in (0, 1)
    ]
    return min(m for m in momentos if m > ahora)


def ruta_backup(config: Config, numero: int) -> Path:
    return BASE_DIR / f'{config.db_bk_name}_{numero}.backup.gz'


def crear_backup(config: Config | None = None, numero: int = 1) -> Path:
    """Crea el backup del horario indicado y devuelve su ruta.

    Trabaja sobre temporales: si algo falla, la copia anterior queda intacta.
    """
    config = config or get_config()
    destino = ruta_backup(config, numero)
    volcado = destino.with_name(destino.name + '.dump.tmp')
    comprimido = destino.with_name(destino.name + '.tmp')
    try:
        _run_pg_dump(config, volcado)
        _comprimir(volcado, comprimido)
        os.replace(comprimido, destino)
    finally:
        volcado.unlink(missing_ok=True)
        comprimido.unlink(missing_ok=True)
    return destino


def _run_pg_dump(config: Config, destino: Path) -> None:
    env = os.environ.copy()
    env['PGPASSWORD'] = config.db_pass  # nunca por línea de comandos
    comando = [
        'pg_dump',
        '-h', config.db_host,
        '-p', str(config.db_port),
        '-U', config.db_user,
        '-d', config.db_name,
        '-w',  # sin contraseña válida debe fallar, no quedarse esperando que alguien la escriba
        '-F', 't',
        '-f', str(destino),
    ]
    try:
        proceso = subprocess.run(comando, env=env, stderr=subprocess.PIPE)
    except FileNotFoundError as e:
        raise RuntimeError('pg_dump no está instalado o no está en el PATH') from e
    if proceso.returncode != 0:
        detalle = proceso.stderr.decode('utf-8', errors='replace').strip()
        raise RuntimeError(f'pg_dump falló (código {proceso.returncode}): {detalle[-500:]}')


def _comprimir(origen: Path, destino: Path) -> None:
    with open(origen, 'rb') as f_in, gzip.open(destino, 'wb') as f_out:
        shutil.copyfileobj(f_in, f_out)
