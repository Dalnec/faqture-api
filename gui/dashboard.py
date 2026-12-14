import json

from flask import Flask, jsonify, render_template, request

from base.comercial.consultas import (
    read_anulados_list, read_guia_payload, read_guias_list, read_nota_credito_payload,
    read_notas_credito_list, read_venta_by_id, read_venta_payload, read_ventas_list,
)
from base.comercial.db import (
    actualizar_credenciales_api, actualizar_estado_venta, get_connection, read_empresa_full,
)
from config import get_config
from dominio import EstadoEnvio
from logger import get_logger

log = get_logger()

app = Flask(__name__, template_folder='templates')

_db_status = False
_api_status = False


def set_status(db_ok: bool, api_ok: bool):
    global _db_status, _api_status
    _db_status = db_ok
    _api_status = api_ok


@app.route('/')
def dashboard():
    empresa = read_empresa_full()
    doc_stats = _get_doc_stats()
    return render_template(
        'dashboard.html',
        db_status=_db_status,
        api_status=_api_status,
        empresa=empresa,
        stats=doc_stats,
    )


@app.route('/empresa', methods=['GET'])
def empresa_page():
    empresa = read_empresa_full()
    return render_template('empresa.html', empresa=empresa, saved=False)


@app.route('/empresa', methods=['POST'])
def empresa_save():
    token = request.form.get('efactur_empresa', '').strip()
    url = request.form.get('efactur_url', '').strip()
    if not token or not url:
        return render_template('empresa.html', empresa=(token, url, '', ''), saved=False, error='Token y URL son obligatorios')
    try:
        actualizar_credenciales_api(token, url)
        return render_template('empresa.html', empresa=(token, url, '', ''), saved=True)
    except Exception as e:
        log.error(f'[DASHBOARD] Error guardando empresa: {e}')
        return render_template('empresa.html', empresa=(token, url, '', ''), saved=False, error=str(e))


@app.route('/documents')
def documents_page():
    tab = request.args.get('tab', 'ventas')
    estado = request.args.get('estado', None)
    serie = request.args.get('serie', None)
    fecha = request.args.get('fecha', None)
    return render_template(
        'documents.html',
        tab=tab,
        estado=estado,
        serie=serie,
        fecha=fecha,
    )


@app.route('/documents/<doc_type>/<int:doc_id>')
def document_detail_page(doc_type, doc_id):
    return render_template('document_detail.html', doc_type=doc_type, doc_id=doc_id)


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
            docs, total = read_anulados_list(page=page, per_page=per_page)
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
        if doc_type == 'ventas':
            payload = read_venta_payload(doc_id)
        elif doc_type == 'notas_credito':
            payload = read_nota_credito_payload(doc_id)
        elif doc_type == 'guias':
            payload = read_guia_payload(doc_id)
        else:
            return jsonify({'error': 'Tipo no soportado'}), 400

        if not payload:
            return jsonify({'error': 'Documento no encontrado'}), 404

        doc = read_venta_by_id(doc_id) if doc_type == 'ventas' else None
        response = {}
        if doc and doc.get('observaciones_declaracion'):
            try:
                response = json.loads(doc['observaciones_declaracion'])
            except (json.JSONDecodeError, TypeError):
                response = {'raw': str(doc['observaciones_declaracion'])}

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
    from envio.backend import ReportadorErrores
    from models.comercial.ventas import leer_documentos
    from procesos import Procesador

    try:
        actualizar_estado_venta(doc_id, 'PENDIENTE')
        comprobante = next((c for c in leer_documentos() if c.id_origen == doc_id), None)
        if comprobante is None:
            return jsonify({'error': 'Documento no encontrado en cola de envio'}), 404

        config = get_config()
        procesador = Procesador(config, ReportadorErrores(config.backend_url, config.client_name))
        emisor = procesador.emisor_actual()
        if emisor is None:
            return jsonify({'error': 'Faltan URL o token en la empresa'}), 400

        resultado = procesador.enviar(emisor, comprobante, 'REENVIO')
        if resultado.estado is not EstadoEnvio.REGISTRADO:
            return jsonify({'success': False, 'estado': resultado.estado.value, 'error': resultado.error})
        return jsonify({'success': True, 'estado': resultado.estado.value, 'message': 'Documento enviado'})
    except Exception as e:
        log.error(f'[DASHBOARD] Error reenviando documento: {e}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/status')
def api_status():
    return jsonify({
        'db': _db_status,
        'api': _api_status,
    })


def _get_doc_stats():
    try:
        with get_connection() as cnx:
            with cnx.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        estado_declaracion,
                        COUNT(*) as total
                    FROM comercial.ventas
                    GROUP BY estado_declaracion
                """)
                rows = cursor.fetchall()
                stats = {row[0]: row[1] for row in rows}
                stats['total'] = sum(stats.values())
                return stats
    except Exception as e:
        log.warning(f'[DASHBOARD] Error consultando documentos: {e}')
        return {'total': 0}


def run_dashboard(host='127.0.0.1', port=5555):
    app.run(host=host, port=port, debug=False, use_reloader=False)
