# Dependencias vendorizadas

## faqture_client

SDK oficial de la API de integradores de Faqture, copiado tal cual (sin modificaciones) para que el
build de Windows no dependa del registro privado de GitLab.

- Origen: `gitlab.com/faqture/faqture-client`, carpeta `python/src/faqture_client`
- Versión: 0.1.0 (commit 48037fa)
- Única dependencia: `requests`

Para actualizarlo, reemplaza la carpeta completa con la del nuevo release y corre `uv run pytest`.
