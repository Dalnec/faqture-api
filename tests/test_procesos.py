from unittest.mock import MagicMock

from base.comercial.db import CredencialesApi
from config import Config
from dominio import CategoriaError, EstadoEnvio, ResultadoEnvio, TipoComprobante
from procesos import Procesador, Proceso


def _config(**cambios):
    base = dict(
        db_name='db', db_user='u', db_pass='p', db_host='h', db_port='5432',
        db_bk_name='bk', db_state=False, db_drive=False, db_time='00:00:00', db_time2='23:59:00',
        state_doc=True, state_anul=False, state_ncredi=False, state_nventas=False, state_guia=False,
        date_header='2025-01-01',
    )
    base.update(cambios)
    return Config(**base)


class EmisorFalso:
    nombre = 'falso'

    def __init__(self, resultado, soportados=(TipoComprobante.DOCUMENTO,)):
        self.resultado = resultado
        self.soportados = soportados
        self.enviados = []

    def soporta(self, tipo):
        return tipo in self.soportados

    def enviar(self, comprobante):
        self.enviados.append(comprobante)
        return self.resultado


def _procesador(emisor, procesos, credenciales=CredencialesApi('tok', 'http://api')):
    guardar = MagicMock()
    reportador = MagicMock()
    fabrica = MagicMock(return_value=emisor)
    procesador = Procesador(
        _config(), reportador, procesos=procesos,
        leer_credenciales=lambda: credenciales, fabrica_emisor=fabrica, guardar=guardar,
    )
    return procesador, guardar, reportador, fabrica


def test_envia_guarda_y_no_reporta_si_todo_sale_bien(factura, monkeypatch):
    monkeypatch.setattr('procesos.time.sleep', lambda _: None)
    emisor = EmisorFalso(ResultadoEnvio(EstadoEnvio.REGISTRADO, 'ok'))
    procesos = [Proceso('ENVIO', TipoComprobante.DOCUMENTO, True, lambda: [factura])]
    procesador, guardar, reportador, _ = _procesador(emisor, procesos)

    procesador.ejecutar_ciclo()

    assert emisor.enviados == [factura]
    guardar.assert_called_once_with(factura, emisor.resultado)
    reportador.reportar.assert_not_called()


def test_reporta_errores_al_backend(factura, monkeypatch):
    monkeypatch.setattr('procesos.time.sleep', lambda _: None)
    resultado = ResultadoEnvio(EstadoEnvio.RECHAZADO, '{}', error='RUC inválido',
                               categoria_error=CategoriaError.RECHAZO)
    procesos = [Proceso('ENVIO', TipoComprobante.DOCUMENTO, True, lambda: [factura])]
    procesador, _, reportador, _ = _procesador(EmisorFalso(resultado), procesos)

    procesador.ejecutar_ciclo()

    reportador.reportar.assert_called_once_with('rejection', 'F001-100', 'RUC inválido')


def test_omite_procesos_deshabilitados_o_no_soportados():
    leer = MagicMock(return_value=[])
    procesos = [
        Proceso('ENVIO', TipoComprobante.DOCUMENTO, False, leer),
        Proceso('NOTA_VENTA', TipoComprobante.NOTA_VENTA, True, leer),
    ]
    procesador, _, _, _ = _procesador(EmisorFalso(None), procesos)

    procesador.ejecutar_ciclo()

    leer.assert_not_called()


def test_sin_credenciales_no_envia():
    leer = MagicMock(return_value=[])
    procesos = [Proceso('ENVIO', TipoComprobante.DOCUMENTO, True, leer)]
    procesador, _, _, fabrica = _procesador(EmisorFalso(None), procesos, credenciales=CredencialesApi('', ''))

    procesador.ejecutar_ciclo()

    fabrica.assert_not_called()
    leer.assert_not_called()


def test_recrea_el_emisor_solo_si_cambian_las_credenciales():
    credenciales = [CredencialesApi('a', 'http://1'), CredencialesApi('a', 'http://1'), CredencialesApi('b', 'http://1')]
    procesador, _, _, fabrica = _procesador(EmisorFalso(None), [])
    procesador._leer_credenciales = lambda: credenciales.pop(0)

    for _ in range(3):
        procesador.ejecutar_ciclo()

    assert fabrica.call_count == 2


def test_un_error_no_detiene_el_resto_del_lote(factura, monkeypatch):
    monkeypatch.setattr('procesos.time.sleep', lambda _: None)
    emisor = EmisorFalso(ResultadoEnvio(EstadoEnvio.REGISTRADO, 'ok'))
    procesos = [Proceso('ENVIO', TipoComprobante.DOCUMENTO, True, lambda: [factura, factura])]
    procesador, guardar, _, _ = _procesador(emisor, procesos)
    guardar.side_effect = [RuntimeError('BD caída'), None]

    procesador.ejecutar_ciclo()

    assert len(emisor.enviados) == 2


def test_error_de_credencial_corta_el_ciclo(factura, monkeypatch):
    monkeypatch.setattr('procesos.time.sleep', lambda _: None)
    resultado = ResultadoEnvio.reintentar(CategoriaError.CREDENCIAL, '401')
    emisor = EmisorFalso(resultado, soportados=(TipoComprobante.DOCUMENTO, TipoComprobante.GUIA))
    leer_guias = MagicMock(return_value=[factura])
    procesos = [
        Proceso('ENVIO', TipoComprobante.DOCUMENTO, True, lambda: [factura, factura, factura]),
        Proceso('GUIA', TipoComprobante.GUIA, True, leer_guias),
    ]
    procesador, _, _, _ = _procesador(emisor, procesos)

    assert procesador.ejecutar_ciclo() is CategoriaError.CREDENCIAL
    assert len(emisor.enviados) == 1
    leer_guias.assert_not_called()


def test_un_rechazo_no_corta_el_ciclo(factura, monkeypatch):
    monkeypatch.setattr('procesos.time.sleep', lambda _: None)
    resultado = ResultadoEnvio(EstadoEnvio.RECHAZADO, '{}', error='RUC inválido',
                               categoria_error=CategoriaError.RECHAZO)
    emisor = EmisorFalso(resultado)
    procesos = [Proceso('ENVIO', TipoComprobante.DOCUMENTO, True, lambda: [factura, factura])]
    procesador, _, _, _ = _procesador(emisor, procesos)

    assert procesador.ejecutar_ciclo() is None
    assert len(emisor.enviados) == 2


def test_proceso_con_intervalo_no_se_repite_antes_de_tiempo(factura, monkeypatch):
    monkeypatch.setattr('procesos.time.sleep', lambda _: None)
    ahora = [1000.0]
    lecturas = []
    emisor = EmisorFalso(ResultadoEnvio(EstadoEnvio.REGISTRADO, 'ok'))
    procesos = [Proceso('CONSULTA', TipoComprobante.DOCUMENTO, True,
                        lambda: lecturas.append(ahora[0]) or [], cada_segundos=1800)]
    procesador = Procesador(_config(), MagicMock(), procesos=procesos,
                            leer_credenciales=lambda: CredencialesApi('tok', 'http://api'),
                            fabrica_emisor=MagicMock(return_value=emisor), guardar=MagicMock(),
                            reloj=lambda: ahora[0])

    procesador.ejecutar_ciclo()
    ahora[0] += 1799
    procesador.ejecutar_ciclo()
    ahora[0] += 1
    procesador.ejecutar_ciclo()

    assert lecturas == [1000.0, 2800.0]


def test_consulta_de_bajas_solo_con_faqture():
    from procesos import CONSULTA_BAJAS_CADA, procesos_desde_config

    def consulta(proveedor):
        procesos = procesos_desde_config(_config(state_anul=True, proveedor=proveedor))
        return next(p for p in procesos if p.nombre == 'CONSULTA_BAJA')

    assert consulta('faqture').habilitado
    assert consulta('faqture').cada_segundos == CONSULTA_BAJAS_CADA == 1800
    assert not consulta('legacy').habilitado
