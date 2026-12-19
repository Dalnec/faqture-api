"""Estado en vivo del servicio para el dashboard.

Con `--gui` el loop de envío y el dashboard corren en el mismo proceso: el loop escribe aquí y el
dashboard lee una copia. Sin `--gui` nadie lo lee y no cuesta nada.
"""

import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from dominio import CategoriaError


@dataclass
class EstadoServicio:
    proveedor: str = ''
    inicio: datetime | None = None
    ultimo_ciclo: datetime | None = None
    corte: str | None = None                  # categoría que cortó el último ciclo (credential/connection)
    ultimo_error: str | None = None
    ultimo_error_en: datetime | None = None
    backend_url: str = ''
    panel_ok: bool | None = None              # None: sin BACKEND_URL o aún no consultado
    pausado: bool = False
    ultima_sincronizacion: datetime | None = None
    procesos: dict[str, datetime] = field(default_factory=dict)  # última ejecución por proceso
    respaldo: dict[str, Any] = field(default_factory=dict)        # ver base/backup/servicio.py; vacío: BU_STATE off


_estado = EstadoServicio()
_lock = threading.Lock()


def iniciar(proveedor: str, backend_url: str) -> None:
    with _lock:
        _estado.proveedor = proveedor
        _estado.backend_url = backend_url
        _estado.inicio = datetime.now()


def registrar_ciclo(corte: CategoriaError | None) -> None:
    with _lock:
        _estado.ultimo_ciclo = datetime.now()
        _estado.corte = corte.value if corte else None


def registrar_proceso(nombre: str) -> None:
    with _lock:
        _estado.procesos[nombre] = datetime.now()


def registrar_error(referencia: str, error: str) -> None:
    with _lock:
        _estado.ultimo_error = f'{referencia}: {error}'
        _estado.ultimo_error_en = datetime.now()


def registrar_panel(pausado: bool, panel_ok: bool | None, ultima_sincronizacion: datetime | None) -> None:
    with _lock:
        _estado.pausado = pausado
        _estado.panel_ok = panel_ok
        _estado.ultima_sincronizacion = ultima_sincronizacion


def registrar_respaldo(**campos: Any) -> None:
    with _lock:
        _estado.respaldo.update(campos)


def instantanea() -> dict[str, Any]:
    with _lock:
        datos = asdict(_estado)
    datos['procesos'] = dict(datos['procesos'])
    return datos
