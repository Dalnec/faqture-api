"""Ciclo de envío: lee lo pendiente de la BD, lo envía con el emisor configurado y guarda el resultado."""

import json
import time
from dataclasses import dataclass
from typing import Callable

from base.backup.backup import backup, esta_en_ventana
import estado_servicio
from base.comercial.db import CredencialesApi, guardar_resultado, leer_credenciales_api
from config import PROVEEDOR_FAQTURE, Config
from dominio import CategoriaError, Comprobante, EstadoEnvio, ResultadoEnvio, TipoComprobante
from envio.backend import ReportadorErrores
from envio.emisor import Emisor, crear_emisor
from logger import get_logger
from models.comercial.anulaciones import leer_anulaciones, leer_bajas_en_espera
from models.comercial.guias import leer_guias
from models.comercial.notas_credito import leer_notas_credito
from models.comercial.ventas import leer_documentos, leer_notas_venta

log = get_logger()

PAUSA_TRAS_LOTE = 1   # segundos, entre procesos que enviaron algo
PAUSA_TRAS_ERROR = 2  # segundos, si un proceso falló al leer o guardar
CONSULTA_BAJAS_CADA = 30 * 60  # segundos: SUNAT responde los tickets de baja en minutos u horas

# Errores que afectan a todo el lote: si el primero falla así, los demás también fallarán.
CORTAN_EL_CICLO = (CategoriaError.CREDENCIAL, CategoriaError.CONEXION)


@dataclass(frozen=True)
class Proceso:
    nombre: str
    tipo: TipoComprobante
    habilitado: bool
    leer: Callable[[], list[Comprobante]]
    cada_segundos: float = 0  # 0: en cada ciclo; si no, como mucho una vez por intervalo


def procesos_desde_config(config: Config) -> list[Proceso]:
    """Orden de ejecución en cada ciclo. Cada proceso se activa con un flag [MAIN] M_*."""
    return [
        Proceso('ENVIO', TipoComprobante.DOCUMENTO, config.state_doc, leer_documentos),
        Proceso('ANULACION', TipoComprobante.ANULACION, config.state_anul, leer_anulaciones),
        # Solo Faqture: el legacy confirma la baja por su cuenta.
        Proceso('CONSULTA_BAJA', TipoComprobante.CONSULTA_ANULACION,
                config.state_anul and config.proveedor == PROVEEDOR_FAQTURE, leer_bajas_en_espera,
                cada_segundos=CONSULTA_BAJAS_CADA),
        Proceso('NOTA_VENTA', TipoComprobante.NOTA_VENTA, config.state_nventas, leer_notas_venta),
        Proceso('NOTA_CREDITO', TipoComprobante.NOTA_CREDITO, config.state_ncredi, leer_notas_credito),
        Proceso('GUIA', TipoComprobante.GUIA, config.state_guia, leer_guias),
    ]


class Procesador:
    def __init__(
        self,
        config: Config,
        reportador: ReportadorErrores,
        procesos: list[Proceso] | None = None,
        leer_credenciales: Callable[[], CredencialesApi | None] = leer_credenciales_api,
        fabrica_emisor: Callable[..., Emisor] = crear_emisor,
        guardar: Callable[[Comprobante, ResultadoEnvio], None] = guardar_resultado,
        reloj: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self.reportador = reportador
        self.procesos = procesos if procesos is not None else procesos_desde_config(config)
        self._leer_credenciales = leer_credenciales
        self._fabrica_emisor = fabrica_emisor
        self._guardar = guardar
        self._emisor: Emisor | None = None
        self._credenciales: CredencialesApi | None = None
        self._avisos: set[str] = set()
        self._reloj = reloj
        self._ultima_ejecucion: dict[str, float] = {}

    # ------------------------------------------------------------------ ciclo

    def ejecutar_ciclo(self) -> CategoriaError | None:
        """Ejecuta todos los procesos habilitados.

        Devuelve la categoría del error que cortó el ciclo (credencial o conexión), o None si
        terminó normal. Quien llama decide cuánto esperar antes del siguiente intento.
        """
        corte = None
        emisor = self.emisor_actual()
        if emisor is not None:
            for proceso in self.procesos:
                corte = self._ejecutar_proceso(proceso, emisor)
                if corte:
                    break
        self._respaldar()
        estado_servicio.registrar_ciclo(corte)
        return corte

    def emisor_actual(self) -> Emisor | None:
        """Relee las credenciales de comercial.empresa; si cambiaron, recrea el emisor."""
        credenciales = self._leer_credenciales()
        if not credenciales or not credenciales.url or not credenciales.token:
            self._avisar_una_vez('sin-credenciales', '[API] comercial.empresa no tiene efactur_url/efactur_empresa')
            return None
        if credenciales != self._credenciales:
            self._emisor = self._fabrica_emisor(
                self.config.proveedor, credenciales.url, credenciales.token, ssl_verify=self.config.api_ssl_verify,
            )
            self._credenciales = credenciales
            log.info(f'[API] Emisor {self._emisor.nombre} listo | url={credenciales.url}')
        return self._emisor

    def _ejecutar_proceso(self, proceso: Proceso, emisor: Emisor) -> CategoriaError | None:
        if not proceso.habilitado or not self._le_toca(proceso):
            return None
        if not emisor.soporta(proceso.tipo):
            self._avisar_una_vez(
                f'no-soporta-{proceso.tipo.value}',
                f'[{proceso.nombre}] El proveedor {emisor.nombre} no soporta {proceso.tipo.value}; se omite',
            )
            return None
        self._ultima_ejecucion[proceso.nombre] = self._reloj()
        estado_servicio.registrar_proceso(proceso.nombre)
        try:
            comprobantes = proceso.leer()
        except Exception as e:
            log.error(f'[{proceso.nombre}] Error leyendo pendientes: {e}', exc_info=True)
            time.sleep(PAUSA_TRAS_ERROR)
            return None

        for posicion, comprobante in enumerate(comprobantes):
            try:
                resultado = self.enviar(emisor, comprobante, proceso.nombre)
            except Exception as e:
                log.error(f'[{proceso.nombre}] id={comprobante.id_origen} {comprobante.referencia} -> {e}',
                          exc_info=True)
                time.sleep(PAUSA_TRAS_ERROR)
                continue
            if resultado.estado is EstadoEnvio.REINTENTAR and resultado.categoria_error in CORTAN_EL_CICLO:
                restantes = len(comprobantes) - posicion - 1
                log.warning(f'[{proceso.nombre}] Error de {resultado.categoria_error.value}: se corta el ciclo; '
                            f'{restantes} pendiente(s) quedan para el siguiente intento')
                return resultado.categoria_error
        if comprobantes:
            time.sleep(PAUSA_TRAS_LOTE)
        return None

    def _le_toca(self, proceso: Proceso) -> bool:
        ultima = self._ultima_ejecucion.get(proceso.nombre)
        return ultima is None or self._reloj() - ultima >= proceso.cada_segundos

    # ------------------------------------------------------------------ un comprobante

    def enviar(self, emisor: Emisor, comprobante: Comprobante, etiqueta: str) -> ResultadoEnvio:
        """Envía un comprobante, guarda el resultado y lo reporta si hubo error."""
        if self.config.debug:
            log.debug(f'[{etiqueta}] payload id={comprobante.id_origen} '
                      f'{json.dumps(comprobante.payload, indent=2, ensure_ascii=False, default=str)}')

        inicio = time.monotonic()
        resultado = emisor.enviar(comprobante)
        milisegundos = int((time.monotonic() - inicio) * 1000)
        self._guardar(comprobante, resultado)
        self._registrar(etiqueta, comprobante, resultado, milisegundos)

        if resultado.error:
            estado_servicio.registrar_error(comprobante.referencia, resultado.error)
        if resultado.categoria_error:
            self.reportador.reportar(
                resultado.categoria_error.value, comprobante.referencia, resultado.error or resultado.observacion,
            )
        return resultado

    @staticmethod
    def _registrar(etiqueta: str, comprobante: Comprobante, resultado: ResultadoEnvio, ms: int) -> None:
        prefijo = f'[{etiqueta}] id={comprobante.id_origen} {comprobante.referencia}'
        if resultado.estado is EstadoEnvio.REGISTRADO:
            log.info(f'{prefijo} -> PROCESADO ({ms}ms)')
        elif resultado.estado is EstadoEnvio.EN_ESPERA:
            log.info(f'{prefijo} -> ENVIADO, esperando respuesta de SUNAT ({ms}ms)')
        elif resultado.estado is EstadoEnvio.REINTENTAR:
            log.warning(f'{prefijo} -> se reintentará: {resultado.error} ({ms}ms)')
        else:
            log.error(f'{prefijo} -> {resultado.estado.value}: {resultado.error} ({ms}ms)')

    # ------------------------------------------------------------------ backup

    def _respaldar(self) -> None:
        if not self.config.db_state or not esta_en_ventana(self.config):
            return
        try:
            backup(self.config)
        except Exception as e:
            log.error(f'[BACKUP] Error: {e}')

    def _avisar_una_vez(self, clave: str, mensaje: str) -> None:
        if clave not in self._avisos:
            self._avisos.add(clave)
            log.warning(mensaje)
