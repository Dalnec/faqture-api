"""Lectura del final de los logs para el dashboard, sin cargar el archivo entero."""

import re
from pathlib import Path

from logger import LOG_DIR

ARCHIVOS = {'general': 'faqture.log', 'errores': 'faqture_error.log'}
NIVELES = ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')
LEER_BYTES = 512 * 1024
MAX_ENTRADAS = 500
_INICIO = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \[(\w+)\s*\]')
_ANSI = re.compile(r'\x1b\[[0-9;]*m')  # versiones anteriores escribían el color de la consola en el archivo


def ruta(nombre: str, carpeta: Path | None = None) -> Path | None:
    archivo = ARCHIVOS.get(nombre)
    return (carpeta or LOG_DIR) / archivo if archivo else None


def leer_final(archivo: Path, nivel: str = 'DEBUG', texto: str = '', maximo: int = MAX_ENTRADAS,
               leer_bytes: int = LEER_BYTES) -> list[dict]:
    """Últimas entradas (las más nuevas al final). Un traceback va con la línea que lo originó."""
    if not archivo.exists():
        return []
    with archivo.open('rb') as f:
        f.seek(0, 2)
        tamano = f.tell()
        f.seek(max(0, tamano - leer_bytes))
        datos = f.read()
    lineas = _ANSI.sub('', datos.decode('utf-8', errors='replace')).splitlines()
    if tamano > leer_bytes and lineas:
        lineas = lineas[1:]  # la primera puede estar cortada a la mitad

    minimo = NIVELES.index(nivel) if nivel in NIVELES else 0
    texto = texto.strip().lower()
    entradas: list[dict] = []
    for linea in lineas:
        inicio = _INICIO.match(linea)
        if inicio:
            entradas.append({'nivel': inicio.group(1), 'texto': linea})
        elif entradas:
            entradas[-1]['texto'] += '\n' + linea
    filtradas = [
        e for e in entradas
        if (NIVELES.index(e['nivel']) if e['nivel'] in NIVELES else 0) >= minimo
        and (not texto or texto in e['texto'].lower())
    ]
    return filtradas[-maximo:]
