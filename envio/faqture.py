"""Emisor directo a Faqture usando el SDK oficial (vendor/faqture_client).

La URL es la del tenant con /api (https://<tenant>.faqture.com/api) y el token es estático (stk_...).
Ambos se guardan en comercial.empresa (efactur_url, efactur_empresa).
"""

import json
from typing import Any

from dominio import CategoriaError, Comprobante, EstadoEnvio, ResultadoEnvio, TipoComprobante
from logger import get_logger
from vendor.faqture_client import (
    AnnulmentResult,
    AuthenticationError,
    BusinessRuleError,
    FaqtureClient,
    FaqtureError,
    IssueResult,
    NotFoundError,
    Outcome,
    PermissionDeniedError,
    TransportError,
    UnexpectedResponseError,
    ValidationError,
)

log = get_logger()

TIMEOUT_SEGUNDOS = 60
_TIPOS_VENTA = (TipoComprobante.DOCUMENTO, TipoComprobante.NOTA_CREDITO)
_TIPOS_SOPORTADOS = (
    TipoComprobante.DOCUMENTO,
    TipoComprobante.NOTA_CREDITO,
    TipoComprobante.GUIA,
    TipoComprobante.ANULACION,
)


class EmisorFaqture:
    nombre = 'faqture'

    def __init__(self, url: str, token: str, cliente: FaqtureClient | None = None):
        # El SDK siempre verifica TLS: [API] SSL_VERIFY no aplica a este proveedor.
        url = url.rstrip('/')
        if cliente is None and not url.endswith('/api'):
            log.warning(f'[FAQTURE] efactur_url={url} no termina en /api: se esperaba https://<tenant>.faqture.com/api')
        self.cliente = cliente or FaqtureClient(url, token=token, timeout=TIMEOUT_SEGUNDOS)

    def soporta(self, tipo: TipoComprobante) -> bool:
        # Las notas de venta (80) no son comprobantes SUNAT; Faqture no las emite.
        return tipo in _TIPOS_SOPORTADOS

    def enviar(self, comprobante: Comprobante) -> ResultadoEnvio:
        try:
            if comprobante.tipo is TipoComprobante.ANULACION:
                return self._anular(comprobante)
            if comprobante.tipo is TipoComprobante.GUIA:
                resultado = self.cliente.dispatches.issue(adaptar_guia(comprobante.payload))
            else:
                resultado = self._emitir_documento(comprobante.payload)
            return _resultado_emision(comprobante, resultado)
        except FaqtureError as e:
            return _resultado_error(e, comprobante.tipo)
        except ValueError as e:
            # issue_safely exige serie y número explícitos; el SDK valida antes de enviar.
            return ResultadoEnvio(EstadoEnvio.RECHAZADO, json.dumps({'error': str(e)}),
                                  error=str(e), categoria_error=CategoriaError.RECHAZO)

    def _emitir_documento(self, payload: dict[str, Any]) -> IssueResult:
        """Emite; si Faqture ya lo tiene registrado, devuelve el existente (mismo trato que el legacy).

        Pasa al anular en el POS una venta ya declarada: el POS la vuelve a dejar para envío
        (estado ANULADO) y el proceso ENVIO la reenvía antes de pedir la baja.
        """
        try:
            return self.cliente.documents.issue_safely(payload)
        except BusinessRuleError as error:
            if _YA_REGISTRADO not in str(error).lower():
                raise
            try:
                return self.cliente.documents.status(
                    serie=str(payload.get('serie_documento')),
                    number=payload.get('numero_documento'),
                    document_type=payload.get('codigo_tipo_documento'),
                )
            except NotFoundError:
                raise error from None

    def _anular(self, comprobante: Comprobante) -> ResultadoEnvio:
        datos = comprobante.payload
        if not datos.get('external_id'):
            mensaje = 'La venta no tiene external_id de Faqture: no se puede pedir la baja'
            return ResultadoEnvio(EstadoEnvio.RECHAZADO, json.dumps({'error': mensaje}),
                                  error=mensaje, categoria_error=CategoriaError.RECHAZO)
        resultado = self.cliente.annulments.create(
            [{'external_id': datos['external_id'], 'reason': datos['motivo']}],
            reference_date=datos.get('fecha_de_emision'),
        )
        return _resultado_anulacion(resultado)


def adaptar_guia(payload: dict[str, Any]) -> dict[str, Any]:
    """Diferencias del formato de guía de Faqture respecto al legacy."""
    guia = dict(payload)
    placa = guia.pop('numero_de_placa', None)
    if placa:
        # Faqture pide la placa dentro de `vehiculo`, solo letras y números.
        guia['vehiculo'] = {'numero_de_placa': ''.join(c for c in str(placa) if c.isalnum()).upper()}
    try:
        guia['peso_total'] = float(guia['peso_total'])
    except (KeyError, TypeError, ValueError):
        pass
    return guia


def _resultado_emision(comprobante: Comprobante, resultado: IssueResult) -> ResultadoEnvio:
    rechazado = resultado.outcome is Outcome.REJECTED
    if comprobante.tipo in _TIPOS_VENTA:
        observacion = (
            f'{resultado.number};filename:{resultado.filename};'
            f'estado:{resultado.state_type_description or resultado.outcome.value}'
        )
        if rechazado or resultado.response_code:
            observacion += f';{resultado.response_code or ""} {resultado.response_description or ""}'.rstrip()
    else:
        observacion = json.dumps(resultado.raw, default=str)

    if rechazado:
        return ResultadoEnvio(
            EstadoEnvio.RECHAZADO, observacion, external_id=resultado.external_id,
            error=resultado.response_description or 'Rechazado por SUNAT',
            categoria_error=CategoriaError.RECHAZO,
        )
    return ResultadoEnvio(EstadoEnvio.REGISTRADO, observacion, external_id=resultado.external_id)


def _resultado_anulacion(resultado: AnnulmentResult) -> ResultadoEnvio:
    observacion = json.dumps(resultado.raw, default=str)
    if resultado.outcome is Outcome.REJECTED:
        return ResultadoEnvio(EstadoEnvio.RECHAZADO, observacion,
                              error='Baja rechazada por SUNAT', categoria_error=CategoriaError.RECHAZO)
    return ResultadoEnvio(EstadoEnvio.REGISTRADO, observacion)


def _resultado_error(error: FaqtureError, tipo: TipoComprobante) -> ResultadoEnvio:
    """Traduce las excepciones del SDK: lo corregible se marca, lo temporal se reintenta."""
    if isinstance(error, (AuthenticationError, PermissionDeniedError)):
        return ResultadoEnvio.reintentar(CategoriaError.CREDENCIAL, str(error))
    if isinstance(error, (TransportError, UnexpectedResponseError)):
        return ResultadoEnvio.reintentar(CategoriaError.CONEXION, str(error))
    if _es_falla_del_servidor(error):
        return ResultadoEnvio.reintentar(CategoriaError.CONEXION, f'Faqture falló internamente: {error}')
    if isinstance(error, NotFoundError) and _es_url_incorrecta(error, tipo):
        return ResultadoEnvio.reintentar(CategoriaError.CREDENCIAL, f'URL de Faqture incorrecta: {error}')

    detalle: Any = error.errors if isinstance(error, ValidationError) else str(error)
    cuerpo = {'status': error.status_code, 'message': detalle, 'body': error.body}
    if not isinstance(error, (ValidationError, BusinessRuleError, NotFoundError)):
        log.warning(f'[FAQTURE] Error no clasificado: {type(error).__name__}: {error}')
    return ResultadoEnvio(
        EstadoEnvio.RECHAZADO, json.dumps(cuerpo, default=str, ensure_ascii=False),
        error=str(detalle), categoria_error=CategoriaError.RECHAZO,
    )


_YA_REGISTRADO = 'ya se encuentra registrado'

# Fallos internos de Faqture (p. ej. su base de datos) que a veces llegan como 400 en vez de 500.
_MARCAS_FALLA_SERVIDOR = ('failed query', 'internal server error')


def _es_falla_del_servidor(error: FaqtureError) -> bool:
    """El comprobante no tiene la culpa: se reintenta en vez de marcarlo como rechazado."""
    if not isinstance(error, BusinessRuleError):
        return False
    mensaje = str(error).lower()
    return any(marca in mensaje for marca in _MARCAS_FALLA_SERVIDOR)


def _es_url_incorrecta(error: NotFoundError, tipo: TipoComprobante) -> bool:
    """Un 404 al emitir nunca es culpa del comprobante: la URL o el tenant están mal configurados.

    Solo en una baja el 404 puede referirse al documento (external_id que Faqture no conoce).
    """
    if tipo is not TipoComprobante.ANULACION:
        return True
    body = error.body if isinstance(error.body, dict) else {}
    mensaje = str(body.get('message', ''))
    return 'Empresa no registrada' in mensaje or 'Ruta no encontrada' in mensaje
