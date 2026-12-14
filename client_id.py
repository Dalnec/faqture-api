"""Identificador único de esta instalación (se reporta al backend central de monitoreo)."""

import uuid

from config import BASE_DIR

CLIENT_ID_FILE = BASE_DIR / 'client_id.txt'


def get_client_id() -> str:
    if CLIENT_ID_FILE.exists():
        return CLIENT_ID_FILE.read_text().strip()
    client_id = str(uuid.uuid4())
    CLIENT_ID_FILE.write_text(client_id)
    return client_id
