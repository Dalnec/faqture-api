# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Faqture is a Windows-deployed Python service that sends Peruvian electronic invoices (SUNAT CPE) to an external billing API. It reads pending documents from a local PostgreSQL database (the "Kenani" POS DB, schema `comercial`), builds JSON payloads, POSTs/PUTs them to the API, and writes the result back to the DB. Code, comments, logs and docs are in Spanish; keep that convention.

## Commands

```bash
uv sync                                   # install deps (Python >=3.12,<3.14; CI uses 3.13)
uv run python main.py                     # headless service loop
uv run python main.py --gui               # service loop in a thread + system tray + Flask dashboard (port 5555)
uv run python main.py --version

uv run pytest                             # all tests
uv run pytest tests/test_models.py::TestConstruirPayload::test_totales_con_igv   # single test

uv run pyinstaller Faqture.spec           # build faqture.exe (same as CI)
uv run pyinstaller --onefile --console --name updater updater/updater.py

uv export --no-dev --no-hashes --format requirements-txt -o requirements.txt   # after changing dependencies
```

Dependencies live in `pyproject.toml` (+ `uv.lock`, which CI installs with `uv sync --frozen`). `requirements.txt` is generated from the lock for pip users; never edit it by hand.

There is no linter configured.

## Things to know before editing

- config.py define Config y carga config.ini de forma perezosa: get_config() lo lee la primera vez y conserva el resultado. BASE_DIR apunta a la carpeta del ejecutable empaquetado o a la raíz del repo durante el desarrollo.
- Las tablas pertenecen al POS existente, en el esquema comercial. base/comercial/db.py lee efactur_url y efactur_empresa desde comercial.empresa; el dashboard permite editarlos en /empresa. [API] PROVIDER elige el emisor.
- Los tests simulan base de datos y respuestas HTTP. El SDK de Faqture está incluido en vendor/faqture_client para que el build de Windows no dependa del registro privado de GitLab; no lo edites, reemplázalo entero (ver vendor/README.md). tests/fixtures/faqture son respuestas reales de Faqture copiadas del contrato del SDK.
- Los payloads son un contrato con APIs externas: un refactor en models/ no debe cambiar ni un decimal. Las sumas se hacen con acumulación simple (no `sum()`, que en Python ≥3.12 compensa y cambia el último decimal) y los importes se calculan sobre el Decimal de PostgreSQL antes de pasar a float.
- `db._estado_final`: PROCESADO solo si el proveedor registró el comprobante; un RECHAZADO sin external_id queda `ERROR` (el dashboard ya lo filtra y permite reenviar). Fallas internas del proveedor (p. ej. Faqture devolviendo `Failed query` como 400) son REINTENTAR CONEXION, no rechazo.
- Anulación en el POS: la venta ya declarada vuelve a `estado_declaracion='ANULADO'` + `estado_declaracion_anulado='PENDIENTE'`; ENVIO la reenvía (solo mientras la baja está pendiente) y luego ANULACION pide la baja. El legacy devuelve el existente ante un duplicado; `EmisorFaqture._emitir_documento` imita eso consultando `/documents/status` cuando Faqture responde "ya se encuentra registrado".
- Bajas con Faqture: `_guardar_anulacion` deja `estado_declaracion_anulado='ENVIADO'` (EstadoEnvio.EN_ESPERA) y la observación corta de `dominio.SeguimientoBaja` (`baja:<id>;enviada:…`). El proceso `CONSULTA_BAJA` (solo `PROVIDER=faqture`, `cada_segundos=1800`) las consulta: ACEPTADO → PROCESADO, RECHAZADO/EXCEPCION → RECHAZADO, sin respuesta en `PLAZO_RESPUESTA_SUNAT` (24 h) → ERROR. No guardes el JSON completo del proveedor en la observación: el lector depende de `baja:<id>`.
- Backup remoto: no hay credenciales de Google en el cliente. `subida.py` pide una URL temporal a `/subida` y verifica con `/confirmar`; el contrato es igual en los dos sistemas y `PROVIDER` elige cuál (legacy: panel `faqture_back`, con `client_key.txt`; faqture: `client-backups` del Faqture nuevo, con el token `stk_` y el permiso `backups:write`). Cambiarlo exige cambiar los tres repos.
- Dashboard: ver es libre; toda vista que cambia algo (o lee logs/credenciales) lleva `@requiere_clave` de `gui/seguridad.py`, y todo POST/PUT necesita el token CSRF (`app.js` lo agrega a `fetch`; los formularios llevan `csrf_token`). La clave vive como hash en `[GUI] CLAVE_HASH` y se lee en cada uso. Los pedidos de backup/subida los atiende el hilo de backup (`servicio_activo().pedir_*`), nunca el hilo del dashboard. `pausa_local.json` pausa el envío igual que la pausa remota.
- `[GUI] DASHBOARD` decide si `main --gui` levanta el dashboard; `[GUI] SHORTCUT` solo lo usa el instalador (`CrearAccesoDirecto`). `estado_servicio.py` guarda el estado en vivo (último ciclo, corte, panel, último error) que lee el dashboard; solo existe en el mismo proceso (`--gui`).
- El payload no lleva campos internos: el emisor legacy agrega `id_venta` (su API lo exige como cod_sale); Faqture no lo necesita.
- No ejecutes main.py contra una BD con pendientes y credenciales reales: envía comprobantes a SUNAT. Para probar, pon todos los `[MAIN] M_*` en False y `BACKEND_URL` vacío, o usa `Procesador` con un emisor falso.

## Architecture

main.py obtiene get_config(), inicia el pool y ejecuta el loop. En cada ciclo, procesos.Procesador ejecuta procesos_desde_config() en el orden definido; cada proceso se habilita con su flag [MAIN].

Los lectores de models/comercial devuelven list[Comprobante]. Comprobante, TipoComprobante, ResultadoEnvio y EstadoEnvio viven en dominio.py. Procesador elige el Emisor con envio.emisor.crear_emisor(), envía cada comprobante, persiste la respuesta y reporta errores clasificados. Emisor es un Protocol con soporta() y enviar(); envio/legacy.py y envio/faqture.py implementan los proveedores. envio/backend.py contiene el reporte de errores y la sincronización con el backend ([BACKEND] BACKEND_URL): el reporte no repite el mismo error de un comprobante en una hora y se silencia 5 min si el panel no responde. Un REINTENTAR por credencial o conexión corta el ciclo (ejecutar_ciclo devuelve la categoría); main.py espera 60 s y, si fue credencial, consulta el panel en modo urgente (cada minuto) para tomar credenciales corregidas.

base/comercial/db.py mantiene el pool de PostgreSQL, lee credenciales y despacha la escritura mediante _GUARDAR_POR_TIPO. REINTENTAR no modifica la fila; los otros estados se traducen a campos del POS según el tipo. base/comercial/consultas.py contiene consultas de solo lectura para el dashboard. base/backup/ corre en su propio hilo (servicio.py, lo arranca main.loop_de_envio): backup.py hace pg_dump + gzip a las horas BU_TIME y BU_TIME2 (no son una ventana) y subida.py lo copia al Drive de TSI. El SDK oficial vendorizado vive en vendor/faqture_client/.

Al agregar un tipo de comprobante:
1. Añade un lector en models/ que devuelva list[Comprobante].
2. Implementa el soporte del tipo en cada emisor de envio/.
3. Añade la función _guardar_* correspondiente y su entrada en db._GUARDAR_POR_TIPO.
4. Añade el flag en [MAIN] y enlázalo en procesos.procesos_desde_config().

## Release and deployment

- Releases are tag-driven: pushing a `v*` tag runs `.github/workflows/build-release.yml` on Windows, which `sed`-injects the version/build date into `app_info.py`, builds `faqture.exe` (via `Faqture.spec`) and `updater.exe`, and compiles the Inno Setup installer (`installer/installer.iss`) that installs to `C:\Program Files\Faqture\` and registers the Windows service `FaqtureServicio` via NSSM.
- The CI `sed` matches the literal defaults in `app_info.py` (`"1.3.0"`, `"2026-06-27"`). If you change those defaults, update the workflow's patterns too, and keep `pyproject.toml`'s version in sync.
- `installer/installer.iss` writes `config.ini` key by key (`EscribirClave`), pre-filling the wizard from an existing file; in silent mode (the updater runs `/VERYSILENT`) it never changes an existing value, only adds missing keys. When you add a key to `config.py:load_config`, add it to the wizard and to `GuardarConfig` too. The installer writes ANSI, so `config.py` decodes UTF-8 and falls back to cp1252.
- New data directories/templates must be added to `added_files` in `Faqture.spec`, and new runtime-imported packages to `hiddenimports`, or the frozen exe will miss them.
- `updater/updater.py` is a standalone binary that polls GitHub Releases (`Dalnec/faqture-api`) and silently installs new versions.
