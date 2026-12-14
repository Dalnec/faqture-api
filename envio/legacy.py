"""Emisor para el API actual (efactur_url), que responde {data: {cod_sale, filename, state, external_id}}."""

import json
import time
from typing import Any

import requests
from urllib3.exceptions import InsecureRequestWarning

from dominio import CategoriaError, Comprobante, EstadoEnvio, ResultadoEnvio, TipoComprobante
from logger import get_logger

log = get_logger()

TIMEOUT_SEGUNDOS = 60
DOCUMENTO_NO_ENCONTRADO = 'Document not found!'
_TIPOS_VENTA = (TipoComprobante.DOCUMENTO, TipoComprobante.NOTA_VENTA)
_CAMPOS_EXITO = ('cod_sale', 'filename', 'state')  # confirmación mínima de este API


class EmisorLegacy:
    nombre = 'legacy'

    def __init__(self, url: str, token: str, ssl_verify: bool = False):
        self.url = url.rstrip('/')
        self.ssl_verify = ssl_verify
        self.headers = {'Content-type': 'application/json', 'Authorization': f'Bearer {token}'}
        if not ssl_verify:
            requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

    def soporta(self, tipo: TipoComprobante) -> bool:
        return True

    def enviar(self, comprobante: Comprobante) -> ResultadoEnvio:
        metodo, url, cuerpo = self._armar_peticion(comprobante)
        try:
            inicio = time.monotonic()
            respuesta = requests.request(
                metodo, url, json=cuerpo, headers=self.headers,
                verify=self.ssl_verify, timeout=TIMEOUT_SEGUNDOS,
            )
            log.debug(
                f'[LEGACY] {metodo} {url} status={respuesta.status_code} '
                f'time={int((time.monotonic() - inicio) * 1000)}ms body={respuesta.text[:2000]}'
            )
            datos = respuesta.json()
        except requests.RequestException as e:
            return ResultadoEnvio.reintentar(CategoriaError.CONEXION, f'{type(e).__name__}: {e}')
        except ValueError:
            return ResultadoEnvio.reintentar(
                CategoriaError.CONEXION, f'Respuesta no JSON (HTTP {respuesta.status_code})'
            )

        if respuesta.status_code == 200:
            return self._resultado_exitoso(comprobante, datos)
        return self._resultado_error(comprobante, respuesta.status_code, datos)

    def _armar_peticion(self, comprobante: Comprobante) -> tuple[str, str, dict | None]:
        if comprobante.tipo is TipoComprobante.ANULACION:
            return 'PUT', f'{self.url}/api/{comprobante.id_origen}', None
        # Este API identifica el comprobante por id_venta (cod_sale) dentro del JSON.
        return 'POST', self.url, {'id_venta': comprobante.id_origen, **comprobante.payload}

    @staticmethod
    def _resultado_exitoso(comprobante: Comprobante, datos: Any) -> ResultadoEnvio:
        info = datos.get('data') if isinstance(datos, dict) else None
        if not isinstance(info, dict) or not all(info.get(campo) is not None for campo in _CAMPOS_EXITO):
            # Un 200 sin confirmación no prueba que el comprobante se registró: se reintenta.
            return ResultadoEnvio.reintentar(
                CategoriaError.CONEXION, f'HTTP 200 sin {", ".join(_CAMPOS_EXITO)} en data',
            )
        if comprobante.tipo in _TIPOS_VENTA:
            observacion = f"{info.get('cod_sale')};filename:{info.get('filename')};estado:{info.get('state')}"
            return ResultadoEnvio(EstadoEnvio.REGISTRADO, observacion, external_id=info.get('external_id'))
        return ResultadoEnvio(EstadoEnvio.REGISTRADO, json.dumps(datos, default=str))

    @staticmethod
    def _resultado_error(comprobante: Comprobante, status: int, datos: Any) -> ResultadoEnvio:
        if isinstance(datos, dict):
            mensaje = str(datos.get('message', datos.get('error', datos.get('detail', datos))))
        else:
            mensaje = str(datos)

        if status in (401, 403) or 'credential' in mensaje.lower():
            # Credenciales malas: el comprobante queda pendiente hasta que se corrijan.
            return ResultadoEnvio.reintentar(CategoriaError.CREDENCIAL, mensaje)

        if comprobante.tipo is TipoComprobante.ANULACION:
            if DOCUMENTO_NO_ENCONTRADO in mensaje:
                return ResultadoEnvio(EstadoEnvio.NO_ENCONTRADO, error=mensaje, categoria_error=CategoriaError.RECHAZO)
            # Este API no distingue rechazo definitivo de error temporal: la baja se reintenta.
            return ResultadoEnvio.reintentar(CategoriaError.RECHAZO, mensaje)

        return ResultadoEnvio(
            EstadoEnvio.RECHAZADO, json.dumps(datos, default=str),
            error=mensaje, categoria_error=CategoriaError.RECHAZO,
        )
