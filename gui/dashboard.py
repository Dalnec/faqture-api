import json
from datetime import datetime

from flask import Flask, jsonify, render_template, request

import estado_servicio
from app_info import APP_INFO
from base.comercial.consultas import (
    contar_por_estado, read_anulados_list, read_guia_payload, read_guias_list, read_nota_credito_payload,
    read_notas_credito_list, read_venta_by_id, read_venta_payload, read_ventas_list,
)
from base.comercial.db import (
    ESTADO_ENVIADO, actualizar_credenciales_api, actualizar_estado_baja, actualizar_estado_venta,
    check_connection, read_empresa_full,
)
from config import PROVEEDOR_FAQTURE, get_config
from dominio import EstadoEnvio
from logger import get_logger

log = get_logger()

app = Flask(__name__, template_folder='templates')

ESTADOS_BAJA = ('PENDIENTE', 'ENVIADO', 'PROCESADO', 'RECHAZADO', 'ERROR')

_db_status = False


def set_status(db_ok: bool):
    """La bandeja informa el estado de la BD cada 30 s (las páginas lo vuelven a comprobar)."""
    global _db_status
    _db_status = db_ok


def _db_conectada() -> bool:
    try:
        return bool(check_connection())
    except Exception:
        return False


@app.context_processor
def _datos_comunes():
    """Versión y proveedor en todas las páginas (barra superior)."""
    return {'app_version': APP_INFO['version'], 'proveedor': get_config().proveedor}


# ---------------------------------------------------------------- páginas

@app.route('/')
def dashboard():
    return render_template(
        'dashboard.html',
        db_status=_db_conectada(),
        servicio=_servicio(),
        config=get_config(),
        empresa=read_empresa_full(),
        stats=_conteo('estado_declaracion'),
        bajas=_conteo('estado_declaracion_anulado'),
    )


@app.route('/empresa', methods=['GET'])
def empresa_page():
    return _render_empresa(read_empresa_full())


@app.route('/empresa', methods=['POST'])
def empresa_save():
    token = request.form.get('efactur_empresa', '').strip()
    url = request.form.get('efactur_url', '').strip()
    empresa = (token, url, '', '')
    if not token or not url:
        return _render_empresa(empresa, error='Token y URL son obligatorios')
    try:
        actualizar_credenciales_api(token, url)
        return _render_empresa(read_empresa_full(), saved=True)
    except Exception as e:
        log.error(f'[DASHBOARD] Error guardando empresa: {e}')
        return _render_empresa(empresa, error=str(e))


@app.route('/documents')
def documents_page():
    return render_template(
        'documents.html',
        tab=request.args.get('tab', 'ventas'),
        estado=request.args.get('estado'),
        serie=request.args.get('serie'),
        fecha=request.args.get('fecha'),
        consulta_bajas=get_config().proveedor == PROVEEDOR_FAQTURE,
    )


@app.route('/documents/<doc_type>/<int:doc_id>')
def document_detail_page(doc_type, doc_id):
    return render_template('document_detail.html', doc_type=doc_type, doc_id=doc_id)


# ---------------------------------------------------------------- API JSON

@app.route('/api/documents')
def api_documents():
    doc_type = request.args.get('type', 'ventas')
    estado = request.args.get('estado', None)
    serie = request.args.get('serie', None)
    fecha = request.args.get('fecha', None)
    page = int(request.args.get('page', 1))
    per_page = min(int(request.args.get('per_page', 100)), 500)
    try:
        if doc_type == 'ventas':
            docs, total = read_ventas_list(estado=estado, serie=serie, fecha=fecha, page=page, per_page=per_page)
        elif doc_type == 'notas_credito':
            docs, total = read_notas_credito_list(estado=estado, page=page, per_page=per_page)
        elif doc_type == 'guias':
            docs, total = read_guias_list(estado=estado, page=page, per_page=per_page)
        elif doc_type == 'anulados':
            docs, total = read_anulados_list(estado=estado, page=page, per_page=per_page)
        else:
            docs, total = [], 0
        total_pages = max(1, (total + per_page - 1) // per_page)
        return jsonify({
            'documents': docs,
            'count': len(docs),
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': total_pages,
        })
    except Exception as e:
        log.error(f'[DASHBOARD] Error listando documentos: {e}')
        return jsonify({'documents': [], 'count': 0, 'total': 0, 'page': 1, 'per_page': per_page, 'total_pages': 1, 'error': str(e)})


@app.route('/api/documents/<doc_type>/<int:doc_id>/payload')
def api_document_payload(doc_type, doc_id):
    try:
        if doc_type in ('ventas', 'anulados'):
            payload = read_venta_payload(doc_id)
        elif doc_type == 'notas_credito':
            payload = read_nota_credito_payload(doc_id)
        elif doc_type == 'guias':
            payload = read_guia_payload(doc_id)
        else:
            return jsonify({'error': 'Tipo no soportado'}), 400

        if not payload:
            return jsonify({'error': 'Documento no encontrado'}), 404

        doc = read_venta_by_id(doc_id) if doc_type in ('ventas', 'anulados') else None
        response = leer_observacion(doc.get('observaciones_declaracion')) if doc else {}
        return jsonify({'payload': payload, 'response': response})
    except Exception as e:
        log.error(f'[DASHBOARD] Error obteniendo payload: {e}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/documents/<int:doc_id>/status', methods=['PUT'])
def api_update_status(doc_id):
    data = request.get_json()
    nuevo_estado = data.get('estado')
    if not nuevo_estado:
        return jsonify({'error': 'Estado requerido'}), 400
    try:
        actualizar_estado_venta(doc_id, nuevo_estado)
        return jsonify({'success': True})
    except Exception as e:
        log.error(f'[DASHBOARD] Error actualizando estado: {e}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/documents/<int:doc_id>/resend', methods=['POST'])
def api_resend_venta(doc_id):
    """Vuelve a PENDIENTE una factura/boleta y la envía al instante con el proveedor configurado."""
    from models.comercial.ventas import leer_documentos

    try:
        actualizar_estado_venta(doc_id, 'PENDIENTE')
        comprobante = next((c for c in leer_documentos() if c.id_origen == doc_id), None)
        if comprobante is None:
            return jsonify({'error': 'Documento no encontrado en cola de envio'}), 404
        return _enviar_ahora(comprobante, 'REENVIO', 'Documento enviado')
    except Exception as e:
        log.error(f'[DASHBOARD] Error reenviando documento: {e}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/anulaciones/<int:doc_id>/estado', methods=['PUT'])
def api_update_estado_baja(doc_id):
    """PENDIENTE pide una baja nueva; ENVIADO vuelve a consultar la baja guardada."""
    estado = (request.get_json() or {}).get('estado')
    if estado not in ESTADOS_BAJA:
        return jsonify({'error': f'Estado inválido. Opciones: {", ".join(ESTADOS_BAJA)}'}), 400
    try:
        actualizar_estado_baja(doc_id, estado)
        return jsonify({'success': True})
    except Exception as e:
        log.error(f'[DASHBOARD] Error actualizando estado de la baja: {e}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/anulaciones/<int:doc_id>/consultar', methods=['POST'])
def api_consultar_baja(doc_id):
    """Consulta ya a SUNAT (vía Faqture) el ticket de una baja, sin esperar los 30 minutos."""
    from models.comercial.anulaciones import leer_bajas_en_espera

    if get_config().proveedor != PROVEEDOR_FAQTURE:
        return jsonify({'error': 'Solo disponible con PROVIDER = faqture'}), 400
    try:
        actualizar_estado_baja(doc_id, ESTADO_ENVIADO)
        consulta = next((c for c in leer_bajas_en_espera() if c.id_origen == doc_id), None)
        if consulta is None:
            return jsonify({'error': 'La observación no tiene "baja:<id>"; pide la baja de nuevo (PENDIENTE)'}), 404
        return _enviar_ahora(consulta, 'CONSULTA_BAJA', 'Baja consultada')
    except Exception as e:
        log.error(f'[DASHBOARD] Error consultando la baja: {e}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/status')
def api_status():
    servicio = _servicio()
    return jsonify({'db': _db_conectada(), 'api': servicio['api_ok'], 'servicio': servicio})


# ---------------------------------------------------------------- apoyo

def leer_observacion(texto: str | None) -> dict:
    """La observación puede ser JSON (errores) o texto `clave:valor;...` (envíos y bajas)."""
    if not texto:
        return {}
    try:
        valor = json.loads(texto)
        return valor if isinstance(valor, dict) else {'respuesta': valor}
    except (json.JSONDecodeError, TypeError):
        pass
    datos: dict = {}
    for i, parte in enumerate(p.strip() for p in str(texto).split(';')):
        if not parte:
            continue
        clave, separador, valor = parte.partition(':')
        if separador and clave and ' ' not in clave:
            datos[clave] = valor
        else:
            datos['comprobante' if i == 0 else f'detalle{"" if "detalle" not in datos else i}'] = parte
    return datos


def advertencias_credenciales(proveedor: str, url: str, token: str) -> list[str]:
    """Errores típicos al copiar credenciales de un proveedor a otro."""
    url, token = (url or '').strip().rstrip('/'), (token or '').strip()
    avisos = []
    if proveedor == PROVEEDOR_FAQTURE:
        if url and not url.endswith('/api'):
            avisos.append('Con Faqture la URL termina en /api, por ejemplo https://miempresa.faqture.com/api')
        if token and not token.startswith('stk_'):
            avisos.append('Con Faqture el token empieza con stk_ (se genera en Faqture → Integraciones)')
    elif token.startswith('stk_') or url.endswith('/api'):
        avisos.append('Estas credenciales parecen de Faqture, pero PROVIDER = legacy en config.ini')
    return avisos


def _render_empresa(empresa, saved=False, error=None):
    config = get_config()
    token, url = (empresa[0], empresa[1]) if empresa else ('', '')
    return render_template(
        'empresa.html', empresa=empresa, saved=saved, error=error, config=config,
        avisos=advertencias_credenciales(config.proveedor, url, token),
    )


def _enviar_ahora(comprobante, etiqueta: str, mensaje_ok: str):
    from envio.backend import ReportadorErrores
    from procesos import Procesador

    config = get_config()
    procesador = Procesador(config, ReportadorErrores(config.backend_url, config.client_name))
    emisor = procesador.emisor_actual()
    if emisor is None:
        return jsonify({'error': 'Faltan URL o token en la empresa'}), 400
    resultado = procesador.enviar(emisor, comprobante, etiqueta)
    if resultado.estado in (EstadoEnvio.REGISTRADO, EstadoEnvio.EN_ESPERA):
        mensaje = 'SUNAT aún no responde; se volverá a consultar' if resultado.estado is EstadoEnvio.EN_ESPERA \
            else mensaje_ok
        return jsonify({'success': True, 'estado': resultado.estado.value, 'message': mensaje})
    return jsonify({'success': False, 'estado': resultado.estado.value, 'error': resultado.error})


def _servicio() -> dict:
    servicio = estado_servicio.instantanea()
    servicio['api_ok'] = servicio['ultimo_ciclo'] is not None and servicio['corte'] is None
    for clave in ('inicio', 'ultimo_ciclo', 'ultimo_error_en', 'ultima_sincronizacion'):
        servicio[clave] = _hora(servicio[clave])
    servicio['procesos'] = {nombre: _hora(cuando) for nombre, cuando in servicio['procesos'].items()}
    return servicio


def _hora(valor: datetime | None) -> str | None:
    return valor.strftime('%Y-%m-%d %H:%M:%S') if valor else None


def _conteo(columna: str) -> dict:
    try:
        return contar_por_estado(columna)
    except Exception as e:
        log.warning(f'[DASHBOARD] Error consultando {columna}: {e}')
        return {'total': 0}


def run_dashboard(host='127.0.0.1', port=5555):
    app.run(host=host, port=port, debug=False, use_reloader=False)
