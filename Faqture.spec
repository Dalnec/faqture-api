# -*- mode: python ; coding: utf-8 -*-
import os

block_cipher = None

added_files = [
    ('models', 'models'),
    ('base', 'base'),
    ('gui/templates', 'gui/templates'),
    ('gui/static', 'gui/static'),
    ('logo.ico', '.'),
]

a = Analysis(
    ['main.py'],
    pathex=[os.getcwd()],
    binaries=[],
    datas=added_files,
    hiddenimports=[
        'psycopg2',
        'psycopg2._psycopg',
        'psycopg2.pool',
        'configparser',
        'logging.handlers',
        'json',
        'colorama',
        'flask',
        'flask.json',
        'jinja2',
        'markupsafe',
        'werkzeug',
        'werkzeug.serving',
        'pystray._win32',
        'PIL',
        # Módulos del proyecto que se importan de forma diferida
        'procesos',
        'dominio',
        'envio.emisor',
        'envio.legacy',
        'envio.faqture',
        'envio.backend',
        'gui.tray',
        'gui.dashboard',
        'gui.seguridad',
        'gui.avisos',
        'gui.conexiones',
        'gui.registros',
        'pausa_local',
        'base.comercial.consultas',
        'base.backup.backup',
        'base.backup.servicio',
        'base.backup.subida',
        'vendor.faqture_client',
        'vendor.faqture_client.resources',
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='faqture',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    icon='logo.ico',
)
