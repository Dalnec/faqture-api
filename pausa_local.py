"""Pausa del envío desde esta PC (dashboard), aparte de la pausa remota del panel central.

Se guarda en pausa_local.json para que sobreviva a un reinicio. Con plazo se reanuda sola; sin
plazo queda hasta que alguien pulse Reanudar. Los backups no se pausan.
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from config import BASE_DIR
from logger import get_logger

log = get_logger()

ARCHIVO = BASE_DIR / 'pausa_local.json'
PLAZOS_MINUTOS = (30, 120, 480)


def leer(archivo: Path | None = None, ahora: Callable[[], datetime] = datetime.now) -> dict[str, Any] | None:
    """La pausa vigente, o None. Una pausa vencida se borra."""
    archivo = archivo or ARCHIVO
    if not archivo.exists():
        return None
    try:
        pausa = json.loads(archivo.read_text(encoding='utf-8'))
        hasta = datetime.fromisoformat(pausa['hasta']) if pausa.get('hasta') else None
    except (OSError, ValueError, KeyError, TypeError):
        log.warning(f'[PAUSA] {archivo.name} ilegible: se ignora')
        return None
    if hasta and ahora() >= hasta:
        _borrar(archivo)
        log.info('[PAUSA] Terminó el plazo de la pausa local: se reanuda el envío')
        return None
    return pausa


def pausar(minutos: int | None, motivo: str = '', archivo: Path | None = None,
           ahora: Callable[[], datetime] = datetime.now) -> dict[str, Any]:
    if minutos is not None and minutos not in PLAZOS_MINUTOS:
        raise ValueError(f'Plazo inválido. Opciones: {", ".join(map(str, PLAZOS_MINUTOS))} minutos o sin plazo')
    archivo = archivo or ARCHIVO
    inicio = ahora().replace(microsecond=0)
    pausa = {
        'desde': inicio.isoformat(),
        'hasta': (inicio + timedelta(minutes=minutos)).isoformat() if minutos else None,
        'motivo': motivo.strip()[:200],
    }
    temporal = archivo.with_name(archivo.name + '.tmp')
    temporal.write_text(json.dumps(pausa, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporal, archivo)
    plazo = f"hasta {pausa['hasta'].replace('T', ' ')}" if minutos else 'hasta reanudar'
    log.warning(f"[PAUSA] Envío pausado desde el dashboard ({plazo}){': ' + pausa['motivo'] if pausa['motivo'] else ''}")
    return pausa


def reanudar(archivo: Path | None = None) -> bool:
    archivo = archivo or ARCHIVO
    if not archivo.exists():
        return False
    _borrar(archivo)
    log.info('[PAUSA] Envío reanudado desde el dashboard')
    return True


def _borrar(archivo: Path) -> None:
    try:
        archivo.unlink()
    except FileNotFoundError:
        pass
