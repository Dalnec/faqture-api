"""Hilo de backups: respalda en cada horario y mantiene la copia remota al día.

Corre aparte del envío de comprobantes: un backup largo no lo frena, y una pausa remota del envío no
detiene los backups. Lo hecho se guarda en backup_estado.json para no repetirlo al reiniciar.
"""

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import estado_servicio
from base.backup.backup import (
    HORAS_POR_DEFECTO, Horario, crear_backup, horarios, proximo, ruta_backup, ultimo_vencido,
)
from base.backup.subida import PendienteAprobacion, SinDestino, SinPermiso, Subidor
from client_id import huella_clave
from config import BASE_DIR, PROVEEDOR_LEGACY, Config
from envio.backend import ReportadorErrores
from logger import get_logger

log = get_logger()

ESTADO_FILE = BASE_DIR / 'backup_estado.json'
REVISAR_CADA = 30                      # segundos
REINTENTO_BACKUP = 15 * 60             # tras un pg_dump fallido
ESPERAS_SUBIDA = (60, 300, 900, 1800)  # tras cada fallo de subida; luego siempre la última
ESPERA_APROBACION = 30 * 60


class ServicioRespaldo:
    def __init__(
        self,
        config: Config,
        reportador: ReportadorErrores,
        crear: Callable[[Config, int], Path] = crear_backup,
        subidor: Subidor | None = None,
        archivo_estado: Path = ESTADO_FILE,
        ahora: Callable[[], datetime] = datetime.now,
        reloj: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self.reportador = reportador
        self._crear = crear
        self._subidor = subidor or Subidor(config)
        self._archivo_estado = archivo_estado
        self._ahora = ahora
        self._reloj = reloj
        self._horarios: list[Horario] = []
        self._estado = self._leer_estado()
        self._no_respaldar_hasta = 0.0
        self._no_subir_hasta: dict[str, float] = {}
        self._fallos_subida: dict[str, int] = {}
        self._avisos: set[str] = set()
        # Pedidos del dashboard: los atiende este mismo hilo, así nunca corren dos pg_dump a la vez.
        self._despertar = threading.Event()
        self._pedido_backup = False
        self._pedido_subida = False

    # ------------------------------------------------------------------ pedidos del dashboard

    def pedir_backup(self) -> None:
        """Respaldo inmediato. Reemplaza la copia del último horario vencido y cuenta como hecho."""
        self._pedido_backup = True
        self._despertar.set()

    def pedir_subida(self) -> None:
        """Reintenta ya las copias pendientes, sin esperar la pausa entre intentos."""
        self._pedido_subida = True
        self._despertar.set()

    # ------------------------------------------------------------------ ciclo

    def ejecutar(self, detener: threading.Event) -> None:
        """Bucle del hilo. Con horas inválidas termina: el envío de comprobantes sigue igual."""
        if not self.preparar():
            return
        while not detener.is_set():
            try:
                self.revisar()
            except Exception as e:
                log.error(f'[BACKUP] Error inesperado: {e}', exc_info=True)
                estado_servicio.registrar_respaldo(en_curso=None)
            self._esperar(detener)

    def _esperar(self, detener: threading.Event) -> None:
        for _ in range(REVISAR_CADA):
            if detener.is_set() or self._despertar.is_set():
                break
            detener.wait(1)
        self._despertar.clear()

    def preparar(self) -> bool:
        try:
            self._horarios = horarios(self.config)
        except ValueError as e:
            log.error(f'{e}. Backup desactivado hasta corregir config.ini')
            estado_servicio.registrar_respaldo(error=str(e))
            self.reportador.reportar('backup', 'config.ini', str(e))
            return False
        horas = ' y '.join(h.hora.strftime('%H:%M') for h in self._horarios)
        if tuple(h.hora for h in self._horarios) == HORAS_POR_DEFECTO and self.config.db_time.startswith('00:00'):
            log.warning(f'[BACKUP] BU_TIME/BU_TIME2 tienen la ventana antigua (00:00 a 23:59): se usan {horas}')
        log.info(f"[BACKUP] Backups diarios a las {horas} | Drive: {'ON' if self.config.db_drive else 'OFF'}")
        datos: dict[str, Any] = {
            'ultimo': self._estado.get('creado'), 'subido': self._estado.get('subido'),
            'proximo': proximo(self._horarios, self._ahora()),
            'horarios': [h.hora.strftime('%H:%M') for h in self._horarios],
            'pendientes': list(self._estado.get('pendientes', [])), 'en_curso': None,
        }
        if self.config.db_drive and self.config.proveedor == PROVEEDOR_LEGACY and self.config.backend_url:
            datos['huella'] = huella_clave()
            log.info(f"[BACKUP] Huella de esta instalación para aprobarla en el panel: {datos['huella']}")
        estado_servicio.registrar_respaldo(**datos)
        return True

    def revisar(self) -> None:
        if self._pedido_backup:
            self._pedido_backup = False
            self._respaldar(*ultimo_vencido(self._horarios, self._ahora()), manual=True)
        else:
            self._respaldar_si_toca()
        if self._pedido_subida:
            self._pedido_subida = False
            self._no_subir_hasta.clear()
            if not self._estado.get('pendientes'):
                log.info('[BACKUP] Reintento pedido desde el dashboard: no hay copias pendientes de subir')
        self._subir_pendientes()
        estado_servicio.registrar_respaldo(proximo=proximo(self._horarios, self._ahora()))

    # ------------------------------------------------------------------ backup local

    def _respaldar_si_toca(self) -> None:
        horario, momento = ultimo_vencido(self._horarios, self._ahora())
        # Distinto (no "mayor"): si el reloj de la PC estuvo adelantado, no hay que esperar a esa fecha.
        if self._estado.get('atendido') == momento.isoformat() or self._reloj() < self._no_respaldar_hasta:
            return
        self._respaldar(horario, momento)

    def _respaldar(self, horario: Horario, momento: datetime, manual: bool = False) -> None:
        if manual:
            log.info(f'[BACKUP] Backup pedido desde el dashboard (reemplaza la copia del horario {horario.numero})...')
        else:
            log.info(f"[BACKUP] Creando backup de las {momento.strftime('%H:%M')}...")
        estado_servicio.registrar_respaldo(en_curso='backup')
        try:
            archivo = self._crear(self.config, horario.numero)
        except Exception as e:
            self._no_respaldar_hasta = self._reloj() + REINTENTO_BACKUP
            log.error(f'[BACKUP] No se pudo crear: {e}. Se reintenta en {REINTENTO_BACKUP // 60} min')
            estado_servicio.registrar_respaldo(error=str(e), en_curso=None)
            self.reportador.reportar('backup', f'Horario {horario.numero}', str(e))
            return
        self._no_respaldar_hasta = 0.0

        clave = str(horario.numero)
        self._estado['atendido'] = momento.isoformat()
        self._estado['creado'] = self._ahora().isoformat(timespec='seconds')
        pendientes = set(self._estado.get('pendientes', []))
        if self.config.db_drive:
            pendientes.add(clave)
            self._no_subir_hasta.pop(clave, None)
            self._fallos_subida.pop(clave, None)
        self._estado['pendientes'] = sorted(pendientes)
        self._guardar_estado()
        log.info(f'[BACKUP] Copia local lista: {archivo} ({archivo.stat().st_size / 1024 / 1024:.1f} MB)')
        estado_servicio.registrar_respaldo(ultimo=self._estado['creado'], error=None, en_curso=None,
                                           pendientes=self._estado['pendientes'])

    # ------------------------------------------------------------------ copia remota

    def _subir_pendientes(self) -> None:
        if not self.config.db_drive:
            return
        for clave in list(self._estado.get('pendientes', [])):
            if self._reloj() >= self._no_subir_hasta.get(clave, 0.0):
                self._subir(clave)

    def _subir(self, clave: str) -> None:
        archivo = ruta_backup(self.config, int(clave))
        if not archivo.exists():
            log.warning(f'[BACKUP] Ya no existe {archivo.name}; no hay nada que subir')
            self._quitar_pendiente(clave)
            return
        estado_servicio.registrar_respaldo(en_curso='subida')
        try:
            self._subidor.subir(archivo, int(clave))
        except PendienteAprobacion:
            self._posponer(clave, ESPERA_APROBACION)
            estado_servicio.registrar_respaldo(subida='Pendiente de aprobación de TSI')
            self._avisar_una_vez('aprobacion', '[BACKUP] Copia remota pendiente: TSI debe aprobar esta instalación')
        except SinDestino as e:
            self._posponer(clave, ESPERA_APROBACION)
            estado_servicio.registrar_respaldo(subida=f'Solo copia local: {e}')
            self._avisar_una_vez('destino', f'[BACKUP] Solo copia local: {e}')
        except SinPermiso as e:
            self._posponer(clave, ESPERA_APROBACION)
            self._registrar_fallo_subida(clave, f'Sin permiso: {e}')
        except Exception as e:
            fallos = self._fallos_subida.get(clave, 0)
            self._fallos_subida[clave] = fallos + 1
            self._posponer(clave, ESPERAS_SUBIDA[min(fallos, len(ESPERAS_SUBIDA) - 1)])
            self._registrar_fallo_subida(clave, str(e))
        else:
            self._avisos.clear()
            self._estado['subido'] = self._ahora().isoformat(timespec='seconds')
            self._quitar_pendiente(clave)
            log.info(f'[BACKUP] Copia verificada en Google Drive: {archivo.name}')
            estado_servicio.registrar_respaldo(subido=self._estado['subido'], subida='Al día')
        finally:
            estado_servicio.registrar_respaldo(en_curso=None)

    def _registrar_fallo_subida(self, clave: str, mensaje: str) -> None:
        log.error(f'[BACKUP] No se pudo subir a Drive: {mensaje}. Se reintentará')
        estado_servicio.registrar_respaldo(subida=f'Falló, se reintentará: {mensaje}')
        self.reportador.reportar('backup', f'Drive horario {clave}', mensaje)

    def _posponer(self, clave: str, segundos: float) -> None:
        self._no_subir_hasta[clave] = self._reloj() + segundos

    def _quitar_pendiente(self, clave: str) -> None:
        self._fallos_subida.pop(clave, None)
        self._no_subir_hasta.pop(clave, None)
        self._estado['pendientes'] = [p for p in self._estado.get('pendientes', []) if p != clave]
        self._guardar_estado()
        estado_servicio.registrar_respaldo(pendientes=self._estado['pendientes'])

    # ------------------------------------------------------------------ apoyo

    def _leer_estado(self) -> dict[str, Any]:
        try:
            estado = json.loads(self._archivo_estado.read_text(encoding='utf-8'))
            return estado if isinstance(estado, dict) else {}
        except (OSError, ValueError):
            return {}

    def _guardar_estado(self) -> None:
        temporal = self._archivo_estado.with_name(self._archivo_estado.name + '.tmp')
        temporal.write_text(json.dumps(self._estado, indent=2), encoding='utf-8')
        os.replace(temporal, self._archivo_estado)

    def _avisar_una_vez(self, clave: str, mensaje: str) -> None:
        if clave not in self._avisos:
            self._avisos.add(clave)
            log.warning(mensaje)


_servicio_activo: ServicioRespaldo | None = None


def servicio_activo() -> ServicioRespaldo | None:
    """El servicio de backups de este proceso (None sin BU_STATE o en otro proceso). Lo usa el dashboard."""
    return _servicio_activo


def iniciar_respaldo(config: Config, detener: threading.Event) -> None:
    """Arranca el hilo de backups si [BACKUP] BU_STATE está activo."""
    global _servicio_activo
    if not config.db_state:
        return
    # Reportador propio: el del envío no está pensado para usarse desde dos hilos.
    servicio = ServicioRespaldo(config, ReportadorErrores(config.backend_url, config.client_name))
    _servicio_activo = servicio
    threading.Thread(target=servicio.ejecutar, args=(detener,), name='backup', daemon=True).start()
