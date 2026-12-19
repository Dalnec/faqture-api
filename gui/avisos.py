"""Avisos de la portada: qué hay que atender y qué hacer, de lo más grave a lo menos."""

from datetime import datetime, timedelta
from typing import Any

from config import Config

PENDIENTE_ANTIGUO = timedelta(hours=1)
COPIA_VIEJA = timedelta(hours=26)

ERROR, ALERTA = 'error', 'alerta'


def _aviso(nivel: str, texto: str, accion: str | None = None, destino: str | None = None,
           boton: str | None = None) -> dict[str, Any]:
    """`destino` es un enlace; `accion`, un botón que ejecuta app.js (data-accion)."""
    return {'nivel': nivel, 'texto': texto, 'accion': accion, 'destino': destino, 'boton': boton}


def _fecha(valor: Any) -> datetime | None:
    if isinstance(valor, datetime):
        return valor
    if isinstance(valor, str) and valor:
        try:
            return datetime.fromisoformat(valor)
        except ValueError:
            return None
    return None


def _hace(momento: datetime, ahora: datetime) -> str:
    horas = (ahora - momento).total_seconds() / 3600
    if horas < 1:
        return f'hace {max(1, int(horas * 60))} min'
    if horas < 48:
        return f'hace {int(horas)} h'
    return f'hace {int(horas // 24)} días'


def calcular(*, config: Config, servicio: dict[str, Any], db_ok: bool, stats: dict, bajas: dict,
             pausa: dict | None, pendiente_desde: datetime | None, ahora: datetime) -> list[dict[str, Any]]:
    avisos: list[dict[str, Any]] = []

    if not db_ok:
        avisos.append(_aviso(ERROR, 'No hay conexión con la base de datos: no se puede leer ni enviar nada.',
                             accion='probar-conexiones', boton='Probar conexiones'))
    if servicio.get('corte') == 'credential':
        avisos.append(_aviso(ERROR, 'El proveedor rechaza las credenciales. El envío se reintenta cada minuto.',
                             destino='/empresa', boton='Revisar credenciales'))
    elif servicio.get('corte') == 'connection':
        avisos.append(_aviso(ERROR, 'Sin conexión con el proveedor. El envío se reintenta cada minuto.',
                             accion='probar-conexiones', boton='Probar conexiones'))

    if stats.get('ERROR'):
        avisos.append(_aviso(ERROR, f"{stats['ERROR']} comprobante(s) con error.",
                             destino='/documents?estado=ERROR', boton='Ver errores'))
    bajas_mal = (bajas.get('RECHAZADO') or 0) + (bajas.get('ERROR') or 0)
    if bajas_mal:
        avisos.append(_aviso(ALERTA, f'{bajas_mal} baja(s) rechazada(s) o sin respuesta de SUNAT.',
                             destino='/documents?tab=anulados&estado=' + ('RECHAZADO' if bajas.get('RECHAZADO') else 'ERROR'),
                             boton='Ver bajas'))
    if pendiente_desde and ahora - pendiente_desde > PENDIENTE_ANTIGUO:
        total = stats.get('PENDIENTE') or 0
        avisos.append(_aviso(ALERTA, f'{total} comprobante(s) pendiente(s); el más antiguo es de {_hace(pendiente_desde, ahora)}.',
                             destino='/documents?estado=PENDIENTE', boton='Ver pendientes'))

    if pausa:
        hasta = _fecha(pausa.get('hasta'))
        plazo = f"hasta las {hasta.strftime('%H:%M')}" if hasta and hasta.date() == ahora.date() \
            else (f"hasta {hasta.strftime('%d/%m %H:%M')}" if hasta else 'hasta que alguien lo reanude')
        motivo = f" Motivo: {pausa['motivo']}." if pausa.get('motivo') else ''
        avisos.append(_aviso(ALERTA, f'Envío pausado en esta PC {plazo}.{motivo}',
                             accion='reanudar', boton='Reanudar'))
    if servicio.get('pausado'):
        avisos.append(_aviso(ALERTA, 'Envío pausado desde el panel central de TSI.'))
    if config.backend_url and servicio.get('panel_ok') is False:
        avisos.append(_aviso(ALERTA, 'El panel central de TSI no responde: no llegan errores ni cambios remotos.',
                             accion='probar-conexiones', boton='Probar conexiones'))

    if config.db_state:
        avisos.extend(_avisos_backup(config, servicio.get('respaldo') or {}, ahora))
    return avisos


def _avisos_backup(config: Config, respaldo: dict[str, Any], ahora: datetime) -> list[dict[str, Any]]:
    avisos = []
    if respaldo.get('error'):
        avisos.append(_aviso(ERROR, f"El último backup falló: {str(respaldo['error'])[:200]}",
                             accion='backup-ahora', boton='Hacer backup ahora'))
    ultimo = _fecha(respaldo.get('ultimo'))
    if not respaldo.get('error') and (ultimo is None or ahora - ultimo > COPIA_VIEJA):
        texto = 'Aún no hay copia local de la base.' if ultimo is None \
            else f'La última copia local es de {_hace(ultimo, ahora)}.'
        avisos.append(_aviso(ERROR, texto, accion='backup-ahora', boton='Hacer backup ahora'))

    if not config.db_drive or not respaldo.get('pendientes'):
        return avisos
    subido = _fecha(respaldo.get('subido'))
    referencia = subido or ultimo
    if referencia and ahora - referencia <= COPIA_VIEJA:
        return avisos
    estado = respaldo.get('subida') or ''
    if estado.startswith('Pendiente de aprobación'):
        huella = f" (huella {respaldo['huella']})" if respaldo.get('huella') else ''
        avisos.append(_aviso(ALERTA, f'La copia en Google Drive espera que TSI apruebe esta instalación{huella}.',
                             accion='subir-ahora', boton='Reintentar subida'))
    else:
        desde = f'desde hace {_hace(subido, ahora)[5:]}' if subido else 'todavía'
        avisos.append(_aviso(ALERTA, f"La copia no se sube a Google Drive {desde}. {estado}".strip(),
                             accion='subir-ahora', boton='Reintentar subida'))
    return avisos
