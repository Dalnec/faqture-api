"""Horarios, copia local y reintentos del hilo de backups."""

import gzip
import threading
from datetime import datetime, time
from unittest.mock import MagicMock

import pytest

import estado_servicio
from base.backup import backup as bk
from base.backup import servicio as sv
from base.backup.subida import ErrorSubida, PendienteAprobacion, SinDestino, SinPermiso
from tests.test_procesos import _config


def _dia(texto):
    return datetime.fromisoformat(f'2026-12-{texto}')


CONFIG = _config(db_state=True, db_time='10:50', db_time2='17:30:00')


# ---------------------------------------------------------------- horarios

def test_lee_dos_horas():
    assert bk.horarios(CONFIG) == [bk.Horario(1, time(10, 50)), bk.Horario(2, time(17, 30))]


def test_ventana_antigua_se_traduce():
    assert tuple(h.hora for h in bk.horarios(_config())) == bk.HORAS_POR_DEFECTO


def test_otra_hora_de_medianoche_se_respeta():
    horas = [h.hora for h in bk.horarios(_config(db_time='00:00:00', db_time2='12:00'))]
    assert horas == [time(0, 0), time(12, 0)]


def test_horas_iguales_dejan_un_backup():
    assert len(bk.horarios(_config(db_time='10:50', db_time2='10:50:00'))) == 1


@pytest.mark.parametrize('hora', ['', '25:00', '10.50', 'mañana', '10:61'])
def test_hora_invalida(hora):
    with pytest.raises(ValueError, match='BU_TIME2'):
        bk.horarios(_config(db_time='10:50', db_time2=hora))


@pytest.mark.parametrize('ahora, numero, momento', [
    ('15T08:00', 2, '14T17:30'),   # antes de ambos: el último es de ayer
    ('15T10:49:59', 2, '14T17:30'),
    ('15T10:50', 1, '15T10:50'),
    ('15T13:00', 1, '15T10:50'),
    ('15T17:30', 2, '15T17:30'),
    ('15T23:59', 2, '15T17:30'),
])
@pytest.mark.parametrize('invertidas', [False, True])
def test_ultimo_vencido(ahora, numero, momento, invertidas):
    lista = bk.horarios(CONFIG)
    horario, cuando = bk.ultimo_vencido(lista[::-1] if invertidas else lista, _dia(ahora))
    assert (horario.numero, cuando) == (numero, _dia(momento))


def test_proximo():
    lista = bk.horarios(CONFIG)
    assert bk.proximo(lista, _dia('15T10:50')) == _dia('15T17:30')
    assert bk.proximo(lista, _dia('15T20:00')) == _dia('16T10:50')


# ---------------------------------------------------------------- copia local

def test_crear_backup_reemplaza_la_copia(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, 'BASE_DIR', tmp_path)
    monkeypatch.setattr(bk, '_run_pg_dump', lambda config, destino: destino.write_bytes(b'nuevo'))
    (tmp_path / 'bk_2.backup.gz').write_bytes(b'viejo')
    ruta = bk.crear_backup(CONFIG, 2)
    assert gzip.decompress(ruta.read_bytes()) == b'nuevo'
    assert [p.name for p in tmp_path.iterdir()] == ['bk_2.backup.gz']


def test_si_pg_dump_falla_se_conserva_la_copia_anterior(tmp_path, monkeypatch):
    def falla(config, destino):
        destino.write_bytes(b'a medias')
        raise RuntimeError('sin conexión')
    monkeypatch.setattr(bk, 'BASE_DIR', tmp_path)
    monkeypatch.setattr(bk, '_run_pg_dump', falla)
    (tmp_path / 'bk_1.backup.gz').write_bytes(b'viejo')
    with pytest.raises(RuntimeError):
        bk.crear_backup(CONFIG, 1)
    assert (tmp_path / 'bk_1.backup.gz').read_bytes() == b'viejo'
    assert len(list(tmp_path.iterdir())) == 1


# ---------------------------------------------------------------- hilo

class Escenario:
    def __init__(self, tmp_path, monkeypatch, ahora, **cambios):
        self.tmp, self.ahora, self.segundos = tmp_path, _dia(ahora), 1000.0
        self.config = _config(**{'db_state': True, 'db_time': '10:50', 'db_time2': '17:30', **cambios})
        self.creados = []
        self.fallo_crear = None
        self.subidor = MagicMock()
        self.reportador = MagicMock()
        monkeypatch.setattr(bk, 'BASE_DIR', tmp_path)
        self.reiniciar()

    def reiniciar(self):
        self.servicio = sv.ServicioRespaldo(
            self.config, self.reportador, crear=self._crear, subidor=self.subidor,
            archivo_estado=self.tmp / 'estado.json', ahora=lambda: self.ahora, reloj=lambda: self.segundos)
        assert self.servicio.preparar()

    def _crear(self, config, numero):
        self.creados.append(numero)
        if self.fallo_crear:
            raise self.fallo_crear
        ruta = bk.ruta_backup(config, numero)
        ruta.write_bytes(b'x')
        return ruta

    def a_las(self, momento):
        nuevo = _dia(momento)
        self.segundos += (nuevo - self.ahora).total_seconds()
        self.ahora = nuevo
        self.servicio.revisar()


@pytest.fixture
def escenario(tmp_path, monkeypatch):
    monkeypatch.setattr(sv, 'huella_clave', lambda: 'abcd1234')
    return lambda ahora, **cambios: Escenario(tmp_path, monkeypatch, ahora, **cambios)


def test_un_backup_por_horario(escenario):
    e = escenario('15T10:50')
    for momento in ('15T10:50', '15T10:51', '15T17:29', '15T17:30', '15T23:00', '16T09:00', '16T10:50'):
        e.a_las(momento)
    assert e.creados == [1, 2, 1]


def test_reiniciar_no_duplica(escenario):
    e = escenario('15T11:00')
    e.a_las('15T11:00')
    e.reiniciar()
    e.a_las('15T11:05')
    assert e.creados == [1]


def test_pc_apagada_varios_dias_hace_uno_solo(escenario):
    e = escenario('15T11:00')
    e.a_las('15T11:00')
    e.a_las('19T08:00')
    e.a_las('19T08:30')
    assert e.creados == [1, 2]


def test_reloj_adelantado_y_corregido_vuelve_a_respaldar(escenario):
    e = escenario('28T11:00')
    e.a_las('28T11:00')
    e.ahora = _dia('15T11:00')
    e.servicio.revisar()
    assert e.creados == [1, 1]


def test_estado_corrupto_no_rompe(escenario, tmp_path):
    (tmp_path / 'estado.json').write_text('{roto')
    e = escenario('15T11:00')
    e.a_las('15T11:00')
    assert e.creados == [1]


def test_pg_dump_fallido_reintenta_cada_15_minutos(escenario):
    e = escenario('15T10:50')
    e.fallo_crear = RuntimeError('sin conexión')
    for momento in ('15T10:50', '15T10:51', '15T11:04'):
        e.a_las(momento)
    assert e.creados == [1]
    e.fallo_crear = None
    e.a_las('15T11:05')
    assert e.creados == [1, 1]
    assert e.reportador.reportar.call_args.args[0] == 'backup'


def test_horas_invalidas_no_lanzan_y_terminan_el_hilo():
    reportador = MagicMock()
    servicio = sv.ServicioRespaldo(_config(db_time='x'), reportador, subidor=MagicMock())
    servicio.ejecutar(threading.Event())
    reportador.reportar.assert_called_once()


def test_sin_drive_no_sube(escenario):
    e = escenario('15T11:00')
    e.a_las('15T11:00')
    e.subidor.subir.assert_not_called()


def test_subida_se_reintenta_con_espera_creciente_y_sobrevive_al_reinicio(escenario):
    e = escenario('15T11:00', db_drive=True)
    e.subidor.subir.side_effect = ErrorSubida('corte')
    for momento in ('15T11:00', '15T11:00:30', '15T11:01', '15T11:05', '15T11:06'):
        e.a_las(momento)
    assert e.subidor.subir.call_count == 3  # 11:00, +1 min, +5 min
    e.reiniciar()
    e.subidor.subir.side_effect = None
    e.a_las('15T11:07')
    e.a_las('15T12:00')
    assert e.subidor.subir.call_count == 4
    assert e.creados == [1]


@pytest.mark.parametrize('error, reporta', [
    (PendienteAprobacion(), False), (SinDestino('vacío'), False), (SinPermiso('revocada'), True),
])
def test_sin_aprobacion_pregunta_cada_30_minutos(escenario, error, reporta):
    e = escenario('15T11:00', db_drive=True)
    e.subidor.subir.side_effect = error
    for momento in ('15T11:00', '15T11:29', '15T11:30'):
        e.a_las(momento)
    assert e.subidor.subir.call_count == 2
    assert e.reportador.reportar.called is reporta


def test_huella_solo_en_legacy(escenario):
    estado_servicio._estado.respaldo.clear()
    escenario('15T11:00', db_drive=True, backend_url='https://panel', proveedor='faqture')
    assert 'huella' not in estado_servicio.instantanea()['respaldo']
    escenario('15T11:00', db_drive=True, backend_url='https://panel')
    assert estado_servicio.instantanea()['respaldo']['huella'] == 'abcd1234'


# ---------------------------------------------------------------- pedidos del dashboard

def test_backup_manual_reemplaza_el_ultimo_horario_y_no_duplica(escenario):
    e = escenario('15T11:00')
    e.a_las('15T11:00')
    e.servicio.pedir_backup()
    e.a_las('15T12:00')
    e.a_las('15T12:01')
    assert e.creados == [1, 1]


def test_backup_manual_cuenta_como_el_horario_vencido(escenario):
    e = escenario('15T10:00')
    e.servicio._estado['atendido'] = _dia('14T17:30').isoformat()
    e.servicio.pedir_backup()
    e.a_las('15T11:00')  # ya venció 10:50: el pedido lo cubre
    e.a_las('15T11:01')
    assert e.creados == [1]


def test_backup_manual_ignora_la_espera_tras_un_fallo(escenario):
    e = escenario('15T10:50')
    e.fallo_crear = RuntimeError('sin conexión')
    e.a_las('15T10:50')
    e.fallo_crear = None
    e.servicio.pedir_backup()
    e.a_las('15T10:51')
    assert e.creados == [1, 1]
    assert estado_servicio.instantanea()['respaldo']['en_curso'] is None


def test_reintentar_subida_no_espera(escenario):
    e = escenario('15T10:50', db_drive=True)
    e.subidor.subir.side_effect = ErrorSubida('HTTP 502')
    e.a_las('15T10:50')
    e.a_las('15T10:50:30')
    assert e.subidor.subir.call_count == 1  # la próxima toca en 1 min
    e.subidor.subir.side_effect = None
    e.servicio.pedir_subida()
    e.servicio.revisar()
    assert e.subidor.subir.call_count == 2
    assert estado_servicio.instantanea()['respaldo']['pendientes'] == []


def test_pedido_despierta_al_hilo():
    servicio = sv.ServicioRespaldo(_config(db_state=True, db_time='10:50', db_time2='17:30'), MagicMock(),
                                   subidor=MagicMock())
    servicio.pedir_backup()
    inicio = datetime.now()
    servicio._esperar(threading.Event())
    assert (datetime.now() - inicio).total_seconds() < 1
