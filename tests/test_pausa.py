"""Pausa local del envío (pausa_local.json)."""
from datetime import datetime, timedelta

import pytest

import pausa_local

AHORA = datetime(2026, 12, 18, 10, 0)


def test_pausa_con_plazo_vence_sola(tmp_path):
    archivo = tmp_path / 'pausa.json'
    pausa_local.pausar(30, 'cambio de certificado', archivo, ahora=lambda: AHORA)
    pausa = pausa_local.leer(archivo, ahora=lambda: AHORA + timedelta(minutes=29))
    assert pausa['motivo'] == 'cambio de certificado'
    assert pausa['hasta'] == '2026-12-18T10:30:00'
    assert pausa_local.leer(archivo, ahora=lambda: AHORA + timedelta(minutes=30)) is None
    assert not archivo.exists()


def test_pausa_sin_plazo_sobrevive_hasta_reanudar(tmp_path):
    archivo = tmp_path / 'pausa.json'
    pausa_local.pausar(None, archivo=archivo, ahora=lambda: AHORA)
    # "reinicio": otra lectura del mismo archivo, días después
    assert pausa_local.leer(archivo, ahora=lambda: AHORA + timedelta(days=3))['hasta'] is None
    assert pausa_local.reanudar(archivo)
    assert pausa_local.leer(archivo) is None
    assert not pausa_local.reanudar(archivo)


def test_plazo_invalido(tmp_path):
    with pytest.raises(ValueError):
        pausa_local.pausar(45, archivo=tmp_path / 'p.json')


def test_archivo_corrupto_no_pausa(tmp_path):
    archivo = tmp_path / 'pausa.json'
    archivo.write_text('{roto')
    assert pausa_local.leer(archivo) is None


def test_el_loop_respeta_la_pausa_local(monkeypatch):
    import main

    ciclos = []

    class Sincronizador:
        pausado = False
        panel_ok = None
        ultima_sincronizacion = None

        def __init__(self, *_):
            pass

        def sincronizar(self, *_, **__):
            pass

    class Procesador:
        def __init__(self, *_):
            pass

        def ejecutar_ciclo(self):
            ciclos.append(1)
            main._detener.set()

    estados = iter([{'hasta': None}, None])
    monkeypatch.setattr(main, 'SincronizadorConfig', Sincronizador)
    monkeypatch.setattr(main, 'Procesador', Procesador)
    monkeypatch.setattr(main, 'iniciar_respaldo', lambda *_: None)
    monkeypatch.setattr(main, 'PAUSA_ENTRE_CICLOS', 0)
    monkeypatch.setattr(main.pausa_local, 'leer', lambda: next(estados))
    main._detener.clear()
    try:
        main.loop_de_envio(_config_loop(), main.get_logger())
    finally:
        main._detener.clear()
    assert ciclos == [1]  # el primer ciclo se saltó por la pausa


def _config_loop():
    from tests.test_procesos import _config
    return _config()
