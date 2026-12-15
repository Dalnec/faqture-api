"""Emisor directo a Faqture usando el SDK oficial (vendor/faqture_client).

La URL es la del tenant con /api (https://<tenant>.faqture.com/api) y el token es estático (stk_...).
Ambos se guardan en comercial.empresa (efactur_url, efactur_empresa).
"""

import json
from datetime import datetime, timedelta
from typing import Any, Callable

from dominio import (
    CategoriaError, Comprobante, EstadoEnvio, ResultadoEnvio, SeguimientoBaja, TipoComprobante,
)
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
# Si SUNAT no responde el ticket de una baja en este plazo, se deja de consultar y queda ERROR.
PLAZO_RESPUESTA_SUNAT = timedelta(hours=24)
_TIPOS_VENTA = (TipoComprobante.DOCUMENTO, TipoComprobante.NOTA_CREDITO)
_TIPOS_SOPORTADOS = (
    TipoComprobante.DOCUMENTO,
    TipoComprobante.NOTA_CREDITO,
    TipoComprobante.GUIA,
    TipoComprobante.ANULACION,
    TipoComprobante.CONSULTA_ANULACION,
)
_BAJA_ACEPTADA = (Outcome.ACCEPTED, Outcome.ACCEPTED_WITH_NOTES)
_BAJA_RECHAZADA = (Outcome.REJECTED, Outcome.EXCEPTION)


class EmisorFaqture:
    nombre = 'faqture'

    def __init__(self, url: str, token: str, cliente: FaqtureClient | None = None,
                 reloj: Callable[[], datetime] = datetime.now):
        self._reloj = reloj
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
            if comprobante.tipo is TipoComprobante.CONSULTA_ANULACION:
                return self._consultar_anulacion(comprobante)
            if comprobante.tipo is TipoComprobante.GUIA:
                resultado = self.cliente.dispatches.issue(adaptar_guia(comprobante.payload))
            else:
                resultado = self._emitir_documento(comprobante.payload)
            return _resultado_emision(comprobante, resultado)
        except FaqtureError as e:
            resultado = _resultado_error(e, comprobante.tipo)
            if comprobante.tipo is TipoComprobante.CONSULTA_ANULACION and resultado.estado is EstadoEnvio.RECHAZADO:
                # No poder consultar no significa que SUNAT rechazó la baja: se sigue esperando.
                return self._baja_sin_confirmar(comprobante, f'No se pudo consultar la baja: {e}')
            return resultado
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
        baja = self.cliente.annulments.create(
            [{'external_id': datos['external_id'], 'reason': datos['motivo']}],
            reference_date=datos.get('fecha_de_emision'),
        )
        return _resultado_anulacion(baja, enviada=self._reloj())

    def _consultar_anulacion(self, comprobante: Comprobante) -> ResultadoEnvio:
        """Pregunta por una baja ya enviada; si sigue pendiente en SUNAT, consulta su ticket."""
        id_baja = comprobante.payload['id_baja']
        baja = self.cliente.annulments.get(id_baja)
        if baja.outcome is Outcome.PENDING_SUNAT and baja.ticket:
            # Mismo efecto que el botón "consultar estado" del panel de Faqture.
            baja = self.cliente.annulments.status(baja.id or id_baja)
        resultado = _resultado_anulacion(baja, enviada=self._enviada(comprobante))
        if resultado.estado is EstadoEnvio.EN_ESPERA and self._plazo_vencido(comprobante):
            return _sin_respuesta(resultado.observacion)
        return resultado

    def _baja_sin_confirmar(self, comprobante: Comprobante, error: str) -> ResultadoEnvio:
        if self._plazo_vencido(comprobante):
            seguimiento = SeguimientoBaja(comprobante.payload.get('id_baja'), self._enviada(comprobante))
            return _sin_respuesta(seguimiento.a_texto())
        return ResultadoEnvio.reintentar(None, error)

    def _enviada(self, comprobante: Comprobante) -> datetime:
        return comprobante.payload.get('enviada') or self._reloj()

    def _plazo_vencido(self, comprobante: Comprobante) -> bool:
        return self._reloj() - self._enviada(comprobante) >= PLAZO_RESPUESTA_SUNAT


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


def _resultado_anulacion(baja: AnnulmentResult, enviada: datetime) -> ResultadoEnvio:
    """Observación corta con lo necesario para seguir la baja; no el JSON completo de Faqture."""
    seguimiento = SeguimientoBaja(
        id_baja=baja.id, enviada=enviada, archivo=baja.file_name or '', ticket=baja.ticket or '',
        sunat=baja.sunat_status or baja.status or '',
    )
    if baja.outcome in _BAJA_ACEPTADA:
        return ResultadoEnvio(EstadoEnvio.REGISTRADO, seguimiento.a_texto())
    if baja.outcome in _BAJA_RECHAZADA:
        seguimiento.detalle = _detalle_sunat(baja)
        return ResultadoEnvio(EstadoEnvio.RECHAZADO, seguimiento.a_texto(),
                              error=f'Baja rechazada por SUNAT: {seguimiento.detalle or seguimiento.sunat}',
                              categoria_error=CategoriaError.RECHAZO)
    return ResultadoEnvio(EstadoEnvio.EN_ESPERA, seguimiento.a_texto())


def _detalle_sunat(baja: AnnulmentResult) -> str:
    respuesta = baja.raw.get('sunatResponse')
    if not isinstance(respuesta, dict):
        return ''
    return f"{respuesta.get('code') or ''} {respuesta.get('description') or ''}".strip()


def _sin_respuesta(observacion: str) -> ResultadoEnvio:
    horas = int(PLAZO_RESPUESTA_SUNAT.total_seconds() // 3600)
    mensaje = f'SUNAT no respondió el ticket en {horas} h; revisar la baja en Faqture'
    return ResultadoEnvio(EstadoEnvio.SIN_RESPUESTA, f'{observacion};{mensaje}',
                          error=mensaje, categoria_error=CategoriaError.RECHAZO)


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

    Solo en una baja el 404 puede referirse al documento (external_id que Faqture no conoce) o a la
    propia baja que se consulta.
    """
    if tipo not in (TipoComprobante.ANULACION, TipoComprobante.CONSULTA_ANULACION):
        return True
    body = error.body if isinstance(error.body, dict) else {}
    mensaje = str(body.get('message', ''))
    return 'Empresa no registrada' in mensaje or 'Ruta no encontrada' in mensaje
