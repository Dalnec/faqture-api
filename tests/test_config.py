import pytest

from config import PROVEEDOR_FAQTURE, PROVEEDOR_LEGACY, load_config

INI_MINIMO = """
[BASE]
DB_NAME = testdb
DB_USER = user
DB_PASS = pass
DB_HOST = localhost
DB_PORT = 5432

[BACKUP]
BU_NAME = backup
BU_STATE = True
BU_DRIVE = False
BU_TIME = 00:00:00
BU_TIME2 = 23:59:00

[MAIN]
M_DOC = True
M_ANUL = False
M_NCREDI = True
M_NVENTAS = False
M_GUIA = False

[MODELS]
DATE_HEADER = 2025-01-01
"""


def _escribir(tmp_path, extra=''):
    ruta = tmp_path / 'config.ini'
    ruta.write_text(INI_MINIMO + extra, encoding='utf-8')
    return ruta


def test_lee_secciones_obligatorias(tmp_path):
    config = load_config(_escribir(tmp_path))
    assert config.db_name == 'testdb'
    assert config.db_port == '5432'
    assert config.state_doc is True
    assert config.state_anul is False
    assert config.state_ncredi is True
    assert config.date_header == '2025-01-01'


def test_valores_por_defecto_de_secciones_opcionales(tmp_path):
    config = load_config(_escribir(tmp_path))
    assert config.debug is False
    assert config.api_ssl_verify is False
    assert config.proveedor == PROVEEDOR_LEGACY
    assert config.backend_url == ''
    assert config.poll_interval == 300
    assert config.client_name == ''
    assert config.dashboard is True
    assert config.acceso_directo is True


def test_proveedor_faqture_y_backend(tmp_path):
    extra = """
[API]
PROVIDER = Faqture
SSL_VERIFY = True

[BACKEND]
BACKEND_URL = https://monitor.example.com/
POLL_INTERVAL = 60
"""
    config = load_config(_escribir(tmp_path, extra))
    assert config.proveedor == PROVEEDOR_FAQTURE
    assert config.api_ssl_verify is True
    assert config.backend_url == 'https://monitor.example.com'
    assert config.poll_interval == 60


def test_proveedor_invalido(tmp_path):
    with pytest.raises(ValueError, match='PROVIDER'):
        load_config(_escribir(tmp_path, '\n[API]\nPROVIDER = otro\n'))


def test_archivo_inexistente(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / 'no-existe.ini')


def test_acepta_comentarios_al_final_de_la_linea(tmp_path):
    extra = '\n[API]\nPROVIDER = faqture ; legacy | faqture\nSSL_VERIFY = False ; solo legacy\n'
    config = load_config(_escribir(tmp_path, extra))
    assert config.proveedor == PROVEEDOR_FAQTURE
    assert config.api_ssl_verify is False


def test_config_ini_example_es_valido():
    from config import BASE_DIR
    config = load_config(BASE_DIR / 'config.ini.example')
    assert config.proveedor == PROVEEDOR_LEGACY


def test_lee_config_en_ansi_como_lo_escribe_el_instalador(tmp_path):
    ruta = tmp_path / 'config.ini'
    ruta.write_bytes((INI_MINIMO + '\n[CLIENT]\nCLIENT_NAME=Botica Niño\n').encode('cp1252'))
    assert load_config(ruta).client_name == 'Botica Niño'


def test_lee_config_utf8_con_bom(tmp_path):
    ruta = tmp_path / 'config.ini'
    ruta.write_bytes((INI_MINIMO + '\n[CLIENT]\nCLIENT_NAME=Botica Niño\n').encode('utf-8-sig'))
    assert load_config(ruta).client_name == 'Botica Niño'


def test_seccion_gui(tmp_path):
    config = load_config(_escribir(tmp_path, "\n[GUI]\nDASHBOARD = False\nSHORTCUT = False\n"))
    assert config.dashboard is False
    assert config.acceso_directo is False
