"""Identidad de esta instalación: identificador público y clave privada para subir backups."""

import hashlib
import secrets
import uuid

from config import BASE_DIR

CLIENT_ID_FILE = BASE_DIR / 'client_id.txt'
CLIENT_KEY_FILE = BASE_DIR / 'client_key.txt'


def get_client_id() -> str:
    if CLIENT_ID_FILE.exists():
        return CLIENT_ID_FILE.read_text().strip()
    client_id = str(uuid.uuid4())
    CLIENT_ID_FILE.write_text(client_id)
    return client_id


def get_client_key() -> str:
    """Clave que demuestra al panel legacy que el backup viene de esta PC (client_id no es secreto)."""
    if CLIENT_KEY_FILE.exists():
        clave = CLIENT_KEY_FILE.read_text().strip()
        if clave:
            return clave
    clave = secrets.token_urlsafe(32)
    CLIENT_KEY_FILE.write_text(clave)
    return clave


def huella_clave() -> str:
    """Versión corta y no secreta de la clave, para reconocer la instalación al aprobarla."""
    return hashlib.sha256(get_client_key().encode()).hexdigest()[:8]
