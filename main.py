"""Punto de entrada del servicio Faqture.

    faqture.exe            servicio en consola (loop continuo)
    faqture.exe --gui      loop en segundo plano + icono en bandeja + dashboard web
    faqture.exe --version  muestra la versión y sale
    faqture.exe --clave    define la clave del dashboard (como administrador)
"""

import signal
import sys
import threading

from app_info import APP_INFO, handle_version_arg, show_banner
from base.backup.servicio import iniciar_respaldo
from base.comercial.db import close_pool, init_pool
from config import Config, get_config
import estado_servicio
import pausa_local
from dominio import CategoriaError
from envio.backend import ReportadorErrores, SincronizadorConfig
from logger import get_logger, setup_logger
from procesos import Procesador

PAUSA_ENTRE_CICLOS = 0.5  # segundos
ESPERA_TRAS_CORTE = 60    # segundos: el ciclo se cortó por credenciales o conexión, no insistir en seguida

_detener = threading.Event()


def _al_recibir_senal(signum, frame):
    get_logger().info(f'Señal {signum} recibida, cerrando servicio...')
    _detener.set()


def _registrar_senales() -> None:
    signal.signal(signal.SIGTERM, _al_recibir_senal)
    if hasattr(signal, 'SIGBREAK'):  # Windows: Ctrl+Break / parada de servicio NSSM
        signal.signal(signal.SIGBREAK, _al_recibir_senal)


def _iniciar(config: Config, modo: str):
    log = setup_logger(debug=config.debug)
    show_banner()
    log.info(f"Version {APP_INFO['version']} | Build {APP_INFO['build_date']} | Branch {APP_INFO['source_branch']}")
    log.info(f"Modo {modo} | Proveedor: {config.proveedor} | Debug: {'ON' if config.debug else 'OFF'}")
    init_pool()
    return log


def loop_de_envio(config: Config, log) -> None:
    """Ejecuta ciclos hasta recibir una señal de parada. Respeta la pausa remota y la local."""
    sincronizador = SincronizadorConfig(config.backend_url)
    procesador = Procesador(config, ReportadorErrores(config.backend_url, config.client_name))
    estado_servicio.iniciar(config.proveedor, config.backend_url)
    iniciar_respaldo(config, _detener)
    log.info('Iniciando procesamiento continuo...')
    corte = None
    while not _detener.is_set():
        sincronizador.sincronizar(config.poll_interval, urgente=corte is CategoriaError.CREDENCIAL)
        estado_servicio.registrar_panel(sincronizador.pausado, sincronizador.panel_ok,
                                        sincronizador.ultima_sincronizacion)
        pausado = sincronizador.pausado or pausa_local.leer() is not None
        corte = None if pausado else procesador.ejecutar_ciclo()
        _detener.wait(ESPERA_TRAS_CORTE if corte else PAUSA_ENTRE_CICLOS)


def main() -> None:
    config = get_config()
    log = _iniciar(config, 'consola')
    try:
        loop_de_envio(config, log)
    except KeyboardInterrupt:
        log.info('Interrumpido por el usuario')
    except Exception as e:
        log.error(f'Error crítico: {e}', exc_info=True)
        raise
    finally:
        close_pool()
        log.info('Servicio detenido correctamente')


def main_gui() -> None:
    from gui.tray import iniciar_dashboard, run_tray

    config = get_config()
    log = _iniciar(config, 'GUI')

    def loop_protegido():
        try:
            loop_de_envio(config, log)
        except Exception as e:
            log.error(f'Error crítico en el loop de envío: {e}', exc_info=True)

    threading.Thread(target=loop_protegido, name='envio', daemon=True).start()
    # Como servicio de Windows (sesión 0) el ícono de la bandeja no se ve en el escritorio del
    # usuario: el dashboard (http://127.0.0.1:5555) es la forma de ver el estado. [GUI] DASHBOARD.
    if config.dashboard:
        iniciar_dashboard()
    else:
        log.info('[GUI] Dashboard desactivado ([GUI] DASHBOARD = False)')
    try:
        run_tray()
    except Exception as e:
        log.warning(f'Sin ícono de bandeja ({e}); el envío y el dashboard siguen activos')
        while not _detener.is_set():
            _detener.wait(1)
    finally:
        _detener.set()
        close_pool()


if __name__ == '__main__':
    handle_version_arg()
    if '--clave' in sys.argv or '--clave-desde' in sys.argv:
        from gui.seguridad import comando_clave
        sys.exit(comando_clave(sys.argv))
    _registrar_senales()
    if '--gui' in sys.argv:
        main_gui()
    else:
        main()
