"""Comunicación con el backend central de monitoreo (faqture_back, [BACKEND] BACKEND_URL).

- ReportadorErrores: avisa de los errores de envío para verlos en el panel central. El mismo error
  del mismo comprobante se reporta como máximo una vez cada REPETIR_REPORTE_SEGUNDOS, y si el panel
  no responde se dejan de enviar reportes durante SILENCIO_TRAS_FALLO_SEGUNDOS para no frenar el envío.
- SincronizadorConfig: cada POLL_INTERVAL segundos consulta si el envío está pausado y aplica
  credenciales nuevas enviadas desde el panel. Tras un error de credenciales consulta antes
  (cada INTERVALO_URGENTE_SEGUNDOS) para tomar la corrección cuanto antes.

Si BACKEND_URL está vacío, ambos no hacen nada. Los fallos de red se ignoran a propósito: el
monitoreo nunca debe detener el envío de comprobantes.
"""

import time
from datetime import datetime

import requests

from base.comercial.db import actualizar_credenciales_api
from client_id import get_client_id
from logger import get_logger

log = get_logger()

TIMEOUT_SEGUNDOS = 5
REPETIR_REPORTE_SEGUNDOS = 3600      # el mismo error del mismo comprobante, como máximo 1 vez por hora
SILENCIO_TRAS_FALLO_SEGUNDOS = 300   # si el panel no responde, no reintentar reportes por 5 min
INTERVALO_URGENTE_SEGUNDOS = 60      # consulta al panel tras un error de credenciales


class ReportadorErrores:
    def __init__(self, backend_url: str, client_name: str = '', reloj=time.monotonic):
        self.backend_url = backend_url
        self.client_name = client_name
        self._reloj = reloj
        self._reportados: dict[tuple[str, str, str], float] = {}
        self._silencio_hasta = 0.0

    def reportar(self, categoria: str, referencia: str, mensaje: str) -> None:
        if not self.backend_url:
            return
        ahora = self._reloj()
        if ahora < self._silencio_hasta:
            return
        clave = (categoria, referencia, mensaje)
        ultimo = self._reportados.get(clave)
        if ultimo is not None and ahora - ultimo < REPETIR_REPORTE_SEGUNDOS:
            return
        try:
            requests.post(f'{self.backend_url}/api/faqture-errors', json={
                'client_id': get_client_id(),
                'client_name': self.client_name,
                'error_type': categoria,
                'document_ref': referencia,
                'error_message': mensaje,
            }, timeout=TIMEOUT_SEGUNDOS)
        except Exception:
            self._silencio_hasta = ahora + SILENCIO_TRAS_FALLO_SEGUNDOS
            return
        self._olvidar_vencidos(ahora)
        self._reportados[clave] = ahora

    def _olvidar_vencidos(self, ahora: float) -> None:
        """Evita que el registro de reportes crezca sin límite en un servicio que corre meses."""
        vencidos = [c for c, t in self._reportados.items() if ahora - t >= REPETIR_REPORTE_SEGUNDOS]
        for clave in vencidos:
            del self._reportados[clave]


class SincronizadorConfig:
    def __init__(self, backend_url: str, reloj=time.monotonic):
        self.backend_url = backend_url
        self.pausado = False
        self.panel_ok: bool | None = None          # resultado de la última consulta al panel
        self.ultima_sincronizacion: datetime | None = None
        self._reloj = reloj
        self._ultima_consulta: float | None = None

    def sincronizar(self, intervalo_segundos: int, urgente: bool = False) -> None:
        """Consulta el panel si pasó el intervalo. Con urgente=True el intervalo baja a 1 minuto."""
        if not self.backend_url:
            return
        if urgente:
            intervalo_segundos = min(intervalo_segundos, INTERVALO_URGENTE_SEGUNDOS)
        ahora = self._reloj()
        if self._ultima_consulta is not None and ahora - self._ultima_consulta < intervalo_segundos:
            return
        self._ultima_consulta = ahora
        self.ultima_sincronizacion = datetime.now()
        self._actualizar_pausa()
        self._aplicar_credenciales_pendientes()

    def _actualizar_pausa(self) -> None:
        try:
            respuesta = requests.get(
                f'{self.backend_url}/api/faqture-config',
                params={'client_id': get_client_id()}, timeout=TIMEOUT_SEGUNDOS,
            )
            pausado = bool(respuesta.json().get('paused', False))
            if pausado != self.pausado:
                log.info(f"[CONFIG] Envío {'PAUSADO' if pausado else 'REANUDADO'} desde el backend central")
            self.pausado = pausado
            self.panel_ok = True
        except Exception:
            self.panel_ok = False

    def _aplicar_credenciales_pendientes(self) -> None:
        try:
            respuesta = requests.get(
                f'{self.backend_url}/api/config-updates/pending',
                params={'client_id': get_client_id()}, timeout=TIMEOUT_SEGUNDOS,
            )
            for update in respuesta.json().get('updates', []):
                actualizar_credenciales_api(update['new_token'], update['new_url'])
                log.info('[CONFIG] Credenciales actualizadas desde el backend central')
                requests.put(
                    f"{self.backend_url}/api/config-updates/{update['id']}/apply", timeout=TIMEOUT_SEGUNDOS,
                )
        except Exception as e:
            log.warning(f'[CONFIG] No se pudieron aplicar credenciales pendientes: {e}')
