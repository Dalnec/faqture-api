"""Prueba de conexiones del dashboard. Nunca emite comprobantes ni pide subidas: solo verifica
que cada servicio responda y, donde se puede sin efectos, que acepte las credenciales."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import requests

import estado_servicio
from base.backup.subida import SinDestino, destino_desde_config
from base.comercial.db import check_connection, leer_credenciales_api
from client_id import get_client_id
from config import PROVEEDOR_FAQTURE, Config

TIMEOUT = 10


def _resultado(nombre: str, ok: bool | None, detalle: str) -> dict[str, Any]:
    return {'nombre': nombre, 'ok': ok, 'detalle': detalle}


def probar_bd(config: Config) -> dict[str, Any]:
    nombre = 'Base de datos'
    try:
        if check_connection():
            return _resultado(nombre, True, f'Conectada a {config.db_name} en {config.db_host}:{config.db_port}')
        return _resultado(nombre, False, f'No responde {config.db_host}:{config.db_port}. ¿Está encendido PostgreSQL?')
    except Exception as e:
        return _resultado(nombre, False, f'Error: {e}')


def probar_proveedor(config: Config) -> dict[str, Any]:
    nombre = 'Envío de comprobantes' + (' (Faqture)' if config.proveedor == PROVEEDOR_FAQTURE else ' (legacy)')
    try:
        credenciales = leer_credenciales_api()
    except Exception as e:
        return _resultado(nombre, False, f'No se pudieron leer las credenciales de la base: {e}')
    if not credenciales or not credenciales.url or not credenciales.token:
        return _resultado(nombre, False, 'Faltan la URL o el token en Configuración')
    if config.proveedor == PROVEEDOR_FAQTURE:
        return _probar_faqture(nombre, credenciales.url, credenciales.token)
    try:
        respuesta = requests.get(credenciales.url, timeout=TIMEOUT, verify=config.api_ssl_verify)
    except requests.RequestException as e:
        return _resultado(nombre, False, f'Sin conexión con {credenciales.url}: {type(e).__name__}')
    return _resultado(nombre, True, f'El servidor responde (HTTP {respuesta.status_code}). '
                                    'El token se valida al enviar el próximo comprobante.')


def _probar_faqture(nombre: str, url: str, token: str) -> dict[str, Any]:
    from vendor.faqture_client import FaqtureClient
    from vendor.faqture_client.errors import (
        AuthenticationError, BusinessRuleError, NotFoundError, PermissionDeniedError, TransportError,
        ValidationError,
    )
    try:
        # Consulta de un comprobante que no existe: no emite nada y prueba el token.
        FaqtureClient(url, token=token, timeout=TIMEOUT).documents.status(external_id='prueba-conexion-faqture-api')
    except (NotFoundError, ValidationError, BusinessRuleError):
        return _resultado(nombre, True, 'Conectado; Faqture aceptó el token')
    except AuthenticationError:
        return _resultado(nombre, False, 'Faqture rechazó el token. Revíselo en Configuración')
    except PermissionDeniedError:
        return _resultado(nombre, False, 'El token no tiene permiso para comprobantes')
    except TransportError as e:
        return _resultado(nombre, False, f'Sin conexión con {url}: {e}')
    except Exception as e:
        return _resultado(nombre, False, f'Respuesta inesperada: {e}')
    return _resultado(nombre, True, 'Conectado; Faqture aceptó el token')


def probar_panel(config: Config) -> dict[str, Any]:
    nombre = 'Panel central de TSI'
    if not config.backend_url:
        return _resultado(nombre, None, 'Desactivado: esta PC no reporta al panel')
    try:
        respuesta = requests.get(f'{config.backend_url}/api/faqture-config',
                                 params={'client_id': get_client_id()}, timeout=TIMEOUT)
        respuesta.json()
    except requests.RequestException as e:
        return _resultado(nombre, False, f'Sin conexión con {config.backend_url}: {type(e).__name__}')
    except ValueError:
        return _resultado(nombre, False, f'Respuesta inválida (HTTP {respuesta.status_code})')
    return _resultado(nombre, True, f'Responde ({config.backend_url})')


def probar_backup(config: Config, destino: Callable = destino_desde_config) -> dict[str, Any]:
    nombre = 'Copia en Google Drive'
    if not config.db_state:
        return _resultado(nombre, None, 'Los backups están desactivados en esta PC')
    if not config.db_drive:
        return _resultado(nombre, None, 'Solo copia local: la subida a Drive está desactivada')
    try:
        base = destino(config).url
    except SinDestino as e:
        return _resultado(nombre, False, str(e))
    except Exception as e:
        return _resultado(nombre, False, f'Error: {e}')
    try:
        requests.get(base, timeout=TIMEOUT)
    except requests.RequestException as e:
        return _resultado(nombre, False, f'Sin conexión con el sistema de backups: {type(e).__name__}')
    ultimo = estado_servicio.instantanea()['respaldo'].get('subida')
    return _resultado(nombre, True, 'El sistema de backups responde' + (f'. Último estado: {ultimo}' if ultimo else ''))


def probar_todo(config: Config) -> list[dict[str, Any]]:
    pruebas = (probar_bd, probar_proveedor, probar_panel, probar_backup)
    with ThreadPoolExecutor(max_workers=len(pruebas)) as grupo:
        return list(grupo.map(lambda prueba: prueba(config), pruebas))
