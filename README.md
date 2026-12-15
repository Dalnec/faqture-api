# Faqture API

Sistema de procesamiento continuo de comprobantes electrónicos (facturas, boletas, notas de crédito, notas de venta y guías de remisión) para SUNAT. Lee documentos desde una base de datos PostgreSQL local, los envía a un API externo y actualiza el estado de declaración.

## Requisitos

- Python >= 3.12,<3.14
- PostgreSQL
- `pg_dump` disponible en PATH (para backups)
- Credenciales de Google Cloud (opcional, para backup a Drive)

## Instalación

```bash
# Clonar el repositorio
git clone <repo-url>
cd faqture-api

# Instalar dependencias con uv (recomendado)
uv sync

# O con pip
pip install -r requirements.txt
```

## Configuración

Copiar y editar el archivo de configuración:

```bash
cp config.ini.example config.ini
```

### Secciones de `config.ini`

```ini
; Conexión a PostgreSQL
[BASE]
DB_NAME = nombre_base_datos
DB_USER = postgres
DB_PASS = contraseña
DB_HOST = 127.0.0.1
DB_PORT = 5432

; Backup de base de datos
[BACKUP]
BU_NAME = nombre_backup
BU_STATE = True          ; habilitar backup automático
BU_DRIVE = False         ; subir backup a Google Drive
BU_TIME = 00:00:00       ; hora inicio ventana de backup
BU_TIME2 = 23:59:00      ; hora fin ventana de backup

; Procesos habilitados
[MAIN]
M_DOC = True             ; enviar facturas/boletas
M_ANUL = False           ; enviar anulaciones
M_NCREDI = False         ; enviar notas de crédito
M_NVENTAS = False        ; enviar notas de venta
M_GUIA = False           ; enviar guías de remisión

; Filtro de fecha para consultas
[MODELS]
DATE_HEADER = 2025-01-01

; Opciones de aplicación
[APP]
DEBUG = False

; Opciones de API externa
[API]
PROVIDER = legacy        ; proveedor de envío: legacy | faqture
SSL_VERIFY = False       ; verificar TLS (solo legacy; Faqture siempre verifica TLS)
```

## Proveedores de envío

El proveedor se elige con `[API] PROVIDER`. La URL y el token se leen de `comercial.empresa`
(`efactur_url` y `efactur_empresa`) y se pueden editar en el dashboard, en `/empresa`.

| Proveedor | Configuración y comprobantes |
|-----------|------------------------------|
| `legacy` | Usa la URL y el token Bearer existentes. Envía facturas/boletas, notas de venta (tipo 80), notas de crédito, guías y anulaciones. `SSL_VERIFY` controla la verificación TLS. |
| `faqture` | En `efactur_url`, usa `https://<tenant>.faqture.com/api`; en `efactur_empresa`, el token estático `stk_...`. Envía facturas/boletas, notas de crédito, guías y anulaciones. No soporta notas de venta (tipo 80). El SDK siempre verifica TLS, por lo que `SSL_VERIFY` no aplica. |

Para enviar una anulación con Faqture, la venta debe tener el `external_id` que devolvió Faqture al emitirla. En las guías, el emisor Faqture adapta la placa al campo `vehiculo.numero_de_placa`.

### Estado guardado en la base de datos

`REINTENTAR` no escribe cambios: el registro conserva su estado para volver a procesarse en otro ciclo (errores de credenciales, de conexión o fallas internas del proveedor). `PROCESADO` significa que el proveedor **registró** el comprobante; para ventas también se guarda el `external_id`. Un `RECHAZADO` sin `external_id` (el proveedor no lo registró: validación, regla de negocio, URL incorrecta) queda en `ERROR` con la observación: se corrige el dato y se reenvía desde el dashboard (botón Reenviar o estado PENDIENTE). Un `RECHAZADO` con `external_id` (Faqture lo registró y SUNAT lo rechazó) queda `PROCESADO`, porque reenviarlo lo duplicaría.

| Resultado | Documento o nota de venta (`comercial.ventas`) | Nota de crédito (`comercial.notas_credito_debito`) | Guía (`comercial.guia`) | Anulación (`comercial.ventas`) |
|-----------|--------------------------------------------------|-----------------------------------------------------|-------------------------|--------------------------------|
| `REGISTRADO` | `estado_declaracion = PROCESADO` | `estado_declaracion = PROCESADO` | `estado_declaracion = PROCESADO` | `estado_declaracion = ANULADO`; `estado_declaracion_anulado = PROCESADO` |
| `EN_ESPERA` | — | — | — | `estado_declaracion_anulado = ENVIADO` (baja enviada; se espera a SUNAT) |
| `RECHAZADO` | `ERROR` (o `PROCESADO` si trae `external_id`) | `ERROR` (o `PROCESADO` si trae `external_id`) | `ERROR` (o `PROCESADO` si trae `external_id`) | `estado_declaracion_anulado = RECHAZADO` |
| `SIN_RESPUESTA` | — | — | — | `estado_declaracion_anulado = ERROR` (SUNAT no respondió el ticket en 24 h) |
| `NO_ENCONTRADO` | — | — | — | `estado_declaracion = PENDIENTE` para enviar el documento antes de anularlo |
| `REINTENTAR` | Sin cambios | Sin cambios | Sin cambios | Sin cambios |

### Seguimiento de bajas con Faqture

La baja (RA para facturas, RC para boletas) es asíncrona: SUNAT devuelve un ticket y responde después. Faqture solo consulta esos tickets por su cuenta en empresas en producción, así que el servicio los sigue:

1. Al pedir la baja, la venta queda con `estado_declaracion_anulado = ENVIADO` y una observación corta: `baja:41;enviada:2026-12-14 19:53;archivo:…;ticket:…;SUNAT:PENDIENTE`. El `baja:<id>` es lo que se usa para consultarla.
2. Cada 30 minutos (proceso `CONSULTA_BAJA`, con el mismo flag `M_ANUL`) consulta las bajas en `ENVIADO`: `PROCESADO` si SUNAT la aceptó, `RECHAZADO` con el código y motivo de SUNAT si la rechazó.
3. Si en 24 horas SUNAT no responde, queda `ERROR` y se deja de consultar.

Desde el dashboard (Documentos → Anulados) se puede consultar al instante (**Consultar SUNAT**) o pedir una baja nueva (**Pedir baja de nuevo**, que la deja en `PENDIENTE`). Con el proveedor legacy no hay seguimiento: el legacy confirma la baja por su cuenta.

## Dashboard

El servicio (`faqture.exe --gui`, como lo instala el Setup) levanta el dashboard al arrancar en **http://127.0.0.1:5555**, solo accesible desde el mismo equipo. Como servicio de Windows el ícono de la bandeja no se ve, pero el dashboard funciona igual. Se configura en `config.ini` y en la página **Dashboard** del instalador:

```ini
[GUI]
DASHBOARD = True   ; levantar el dashboard con el servicio (requiere reiniciar el servicio)
SHORTCUT = True    ; el instalador crea "Faqture Dashboard" en el escritorio y el menú Inicio
```

`SHORTCUT` se aplica al instalar o actualizar: con `False` (o con `DASHBOARD = False`) el instalador no crea el acceso directo y borra el de una instalación anterior.

- **Dashboard**: estado de la BD, del envío al API (incluye si está detenido por credenciales o conexión), del panel central y de la consulta de bajas; último error; conteos de documentos y de bajas por estado.
- **Documentos**: listas por tipo con filtro por estado; reenvío de documentos en `ERROR`/`PENDIENTE`; en **Anulados**, el estado de la baja, su observación y las acciones de consulta y nueva baja.
- **Configuración**: URL y token del proveedor (con avisos si no corresponden al `PROVIDER`) y un resumen de solo lectura de `config.ini`.

## Uso

```bash
# Ejecutar el servicio
python main.py

# Ejecutar en modo debug
# (cambiar DEBUG = True en config.ini)

# Ver versión
python main.py --version
```

El servicio corre en loop continuo ejecutando estos procesos en cada ciclo:

1. **Documentos** — lee ventas pendientes y las envía al API
2. **Anulaciones** — envía solicitudes de anulación; con Faqture, cada 30 min consulta a SUNAT las bajas en espera
3. **Notas de venta** — envía notas de venta
4. **Notas de crédito** — envía notas de crédito/débito
5. **Guías de remisión** — envía guías
6. **Backup** — crea backup de la BD (si está habilitado y dentro de la ventana horaria)

## Backup de Base de Datos

El sistema incluye un módulo de backup automático que ejecuta `pg_dump`, comprime el resultado con gzip y opcionalmente lo sube a Google Drive.

### Flujo del backup

```
pg_dump → .backup → gzip → .backup.gz → Google Drive (opcional)
```

1. Verifica si ya existe un backup del día actual (evita duplicados)
2. Ejecuta `pg_dump` con formato tar (`-F t`)
3. Comprime el archivo con gzip
4. Elimina el archivo sin comprimir
5. Si `BU_DRIVE = True`, sube o actualiza el archivo en Google Drive

### Configuración en `config.ini`

```ini
[BACKUP]
BU_NAME = MiBackup              ; nombre base del archivo (genera MiBackup.backup.gz)
BU_STATE = True                 ; habilitar backup automático
BU_DRIVE = True                 ; subir a Google Drive después de comprimir
BU_TIME = 00:00:00              ; inicio de ventana horaria
BU_TIME2 = 23:59:00             ; fin de ventana horaria
```

| Parámetro | Tipo | Descripción |
|-----------|------|-------------|
| `BU_NAME` | string | Nombre base del archivo de backup |
| `BU_STATE` | bool | Habilitar/deshabilitar backup automático |
| `BU_DRIVE` | bool | Subir backup a Google Drive después de crearlo |
| `BU_TIME` | HH:MM:SS | Hora de inicio de la ventana de ejecución |
| `BU_TIME2` | HH:MM:SS | Hora de fin de la ventana de ejecución |

### Ventana horaria

El backup solo se ejecuta si la hora actual está entre `BU_TIME` y `BU_TIME2`. Ejemplos:

```ini
; Ejecutar solo de noche
BU_TIME = 22:00:00
BU_TIME2 = 06:00:00

; Ejecutar en cualquier momento (ventana completa)
BU_TIME = 00:00:00
BU_TIME2 = 23:59:00

; Ejecutar solo en la madrugada
BU_TIME = 01:00:00
BU_TIME2 = 04:00:00
```

El backup se ejecuta una vez por día. Si ya existe un archivo `.backup.gz` con fecha de hoy, se omite.

### Configurar Google Drive

Para habilitar la subida automática a Google Drive:

#### 1. Crear proyecto en Google Cloud Console

1. Ir a [Google Cloud Console](https://console.cloud.google.com/)
2. Crear un proyecto nuevo o seleccionar uno existente
3. Habilitar la **Google Drive API**

#### 2. Crear credenciales OAuth 2.0

1. Ir a **APIs & Services > Credentials**
2. Click en **Create Credentials > OAuth client ID**
3. Seleccionar **Desktop App** como tipo de aplicación
4. Descargar el archivo JSON de credenciales

#### 3. Colocar credenciales

```bash
# El archivo debe llamarse credentials.json y estar en:
base/credentials.json
```

#### 4. Primera autenticación

En la primera ejecución con `BU_DRIVE = True`:

1. El sistema abrirá un navegador para autorización OAuth
2. Iniciar sesión con la cuenta de Google donde están los archivos
3. Aceptar los permisos de acceso a Drive
4. El token se guarda automáticamente en `token.json` (se reutiliza en ejecuciones futuras)

```
Permisos solicitados:
- drive.appdata  — acceso a datos de aplicación
- drive.file     — acceso a archivos creados por la app
```

#### 5. Estructura de archivos

```
faqture-api/
├── base/
│   └── credentials.json   # Credenciales OAuth (NO versionar)
├── token.json             # Token de acceso (se genera automáticamente, NO versionar)
```

> **Importante**: ni `credentials.json` ni `token.json` deben subirse al repositorio. Verificar que estén en `.gitignore`.

### Ejecución manual de backup

```python
from base.backup.backup import backup
backup()
```

### Requisitos del sistema

- `pg_dump` debe estar disponible en el PATH del sistema
- La contraseña de PostgreSQL se pasa por variable de entorno `PGPASSWORD` (no por línea de comandos)
- El usuario de BD necesita permisos de lectura sobre todas las tablas del esquema `comercial`

## Estructura del proyecto

~~~text
faqture-api/
├── main.py                          # Arranque del servicio y loop
├── config.py                        # Configuración tipada y carga perezosa
├── config.ini.example               # Plantilla; copiar a config.ini para ejecutar
├── dominio.py                       # Comprobante, ResultadoEnvio y estados compartidos
├── procesos.py                      # Procesador y procesos habilitados por [MAIN]
├── logger.py                        # Logger de consola y archivos rotativos
├── app_info.py                      # Versión y banner de la aplicación
├── pyproject.toml                   # Dependencias y configuración de pytest
├── Faqture.spec                     # Build de Windows con PyInstaller
├── envio/
│   ├── emisor.py                    # Protocolo Emisor y fábrica de proveedores
│   ├── legacy.py                    # Emisor del API existente
│   ├── faqture.py                   # Emisor directo a Faqture
│   └── backend.py                   # Reporte de errores y sincronización de configuración
├── base/
│   ├── backup/
│   │   ├── backup.py                # Backup PostgreSQL
│   │   └── send_drive.py            # Subida opcional a Google Drive
│   └── comercial/
│       ├── db.py                    # Pool, credenciales y persistencia de resultados
│       └── consultas.py             # Consultas de solo lectura del dashboard
├── models/comercial/                # Lectores y construcción de payloads por tipo
│   ├── base_models.py               # Construcción compartida de datos de venta
│   ├── ventas.py                    # Facturas, boletas y notas de venta
│   ├── notas_credito.py
│   ├── guias.py
│   └── anulaciones.py
├── vendor/faqture_client/           # SDK oficial de Faqture incluido en el repositorio
├── vendor/README.md                 # Origen y versión del SDK
├── gui/                             # Bandeja del sistema y dashboard web
├── tests/                           # Pruebas de configuración, modelos y flujo de envío
├── updater/                         # Auto-updater
└── installer/                       # Instalador de Windows
~~~

El archivo config.ini no se versiona. La aplicación busca la configuración junto al ejecutable empaquetado o en la raíz del repositorio durante el desarrollo.

## Arquitectura

~~~text
models/comercial/* ── list[Comprobante] ──▶ Procesador ──▶ Emisor (legacy | faqture)
       ▲                                      │                    │
       │                                      │ ResultadoEnvio     ▼
 PostgreSQL ◀──── base/comercial/db.py ◀──────┘              API de facturación
~~~

1. Los lectores de models/comercial consultan pendientes y devuelven list[Comprobante], con tipo, ID de origen, referencia y payload.
2. Procesador ejecuta los tipos habilitados por [MAIN], obtiene URL y token de comercial.empresa y elige el emisor con [API] PROVIDER.
3. Cada emisor implementa el protocolo Emisor, envía el comprobante y traduce la respuesta a ResultadoEnvio: REGISTRADO, RECHAZADO, NO_ENCONTRADO o REINTENTAR.
4. base/comercial/db.py persiste el resultado según el tipo. Los errores clasificados se reportan al backend. El backup PostgreSQL se ejecuta al cierre del ciclo si está habilitado y dentro de la ventana configurada.

### Connection pooling

base/comercial/db.py usa psycopg2.pool.ThreadedConnectionPool (1–10 conexiones), inicializado cuando se necesita, con context manager:

~~~python
with get_connection() as cnx:
    with cnx.cursor() as cursor:
        cursor.execute("SELECT ...", (param,))
~~~

main.py inicializa el pool al arrancar y lo cierra con close_pool() al detener el servicio.

## Tests

```bash
# Ejecutar todas las pruebas
uv run pytest -q

# Con verbosidad
uv run pytest -v

# Ejecutar un archivo específico
uv run pytest tests/test_models.py

# Ejecutar un test específico
uv run pytest tests/test_models.py::TestConstruirPayload::test_totales_con_igv
```

La suite cubre: configuración, lectores y modelos, persistencia en la base, ciclo de procesos y emisores legacy/Faqture con respuestas simuladas.

## Dependencias

| Paquete | Uso |
|---------|-----|
| `psycopg2` | Conexión a PostgreSQL |
| `requests` | HTTP al API externo |
| `google-api-python-client` | Google Drive API |
| `google-auth-oauthlib` | OAuth2 para Drive |
| `pyodbc` | Conexión ODBC (futuro) |
| `pytest` | Framework de tests |

## Logs

Los logs se escriben en `logs/` con rotación automática (5 MB, 5 backups):

- `faqture.log` — todos los niveles
- `faqture_error.log` — solo ERROR y CRITICAL

Formato: `2025-06-15 10:30:00 [INFO    ] [module:42] mensaje`

En consola se muestran con colores ANSI.

## Empaquetado y Distribución

### Flujo de Release

1. Asegurarse de que la versión en `app_info.py` (o la variable de entorno `APP_VERSION`) esté actualizada
2. Crear y push un tag:
   ```bash
   git tag v1.3.0
   git push origin v1.3.0
   ```
3. Si el tag ya existe, eliminarlo y recrearlo:
   ```bash
   git tag -d v1.3.0
   git push origin :refs/tags/v1.3.0
   git tag v1.3.0
   git push origin v1.3.0
   ```
4. GitHub Actions ejecuta automáticamente el workflow `build-release.yml`:
   - Compila `faqture.exe` y `updater.exe` con PyInstaller
   - Descarga NSSM 2.24
   - Compila el instalador con Inno Setup
   - Crea un GitHub Release con el instalador adjunto
   - Si el tag lleva guion (`v2.0.1-rc1`) el release sale como **prerelease**: los updaters no lo instalan. Úsalo para probar el instalador antes de publicar la versión final.

### Build Local

```bash
# Instalar dependencias de desarrollo
uv sync

# Compilar ejecutables
uv run pyinstaller --onefile --console --name faqture main.py
uv run pyinstaller --onefile --console --name updater updater/updater.py

# Compilar instalador (requiere Inno Setup instalado)
ISCC.exe /DAPP_VERSION=2.0.1 installer\installer.iss
```

### Variables de Entorno (CI)

| Variable | Uso |
|----------|-----|
| `APP_VERSION` | Versión inyectada en `app_info.py` durante el build |
| `APP_BUILD_DATE` | Fecha de build inyectada en `app_info.py` |

### Instalador

El instalador (Inno Setup) realiza:

1. Copia `faqture.exe`, `updater.exe`, `nssm.exe` y `version.txt` a `C:\Program Files\Faqture\`
2. Genera `config.ini` con lo ingresado en el asistente:

   | Página | Claves |
   |--------|--------|
   | Conexión a Base de Datos | `[BASE]` DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS |
   | Configuración de Backup | `[BACKUP]` BU_NAME, BU_TIME, BU_TIME2, BU_STATE, BU_DRIVE |
   | Procesos Habilitados | `[MAIN]` M_DOC, M_ANUL, M_NCREDI, M_NVENTAS, M_GUIA |
   | Opciones de Aplicación | `[MODELS]` DATE_HEADER, `[API]` PROVIDER (legacy / faqture), SSL_VERIFY, `[APP]` DEBUG |
   | Dashboard | `[GUI]` DASHBOARD, SHORTCUT |
   | Monitoreo Central | `[BACKEND]` BACKEND_URL, POLL_INTERVAL, `[CLIENT]` CLIENT_NAME (por defecto, el nombre del equipo) |

   La URL y el token del proveedor no van en `config.ini`: se configuran en `comercial.empresa` o en el dashboard (`/empresa`).
3. Instala `FaqtureServicio` como servicio Windows via NSSM
4. Configura logs en `service.log`
5. Crea tarea programada `FaqtureUpdater` (cada 6 horas)
6. Inicia el servicio automáticamente

**Actualizaciones:** si ya existe un `config.ini`, el asistente muestra sus valores y escribe clave por clave (no borra claves extra ni comentarios). En modo silencioso (`/VERYSILENT`, el que usa el updater) **no cambia ningún valor existente**: solo agrega las claves nuevas con su valor por defecto.

### Auto-Actualización

El updater (`updater.exe`) se ejecuta cada 6 horas via tarea programada:

1. Lee `version.txt` del directorio de instalación
2. Consulta la última release en GitHub (`GET /repos/Dalnec/faqture-api/releases/latest`)
3. Compara versiones (sem tolerante a prefijo `v`)
4. Si hay nueva versión:
   - Descarga el `*Setup.exe` de la release
   - Detiene el servicio (`nssm stop FaqtureServicio`)
   - Ejecuta el instalador silencioso
   - El servicio se reinicia automáticamente

### Requisito: FAQTURE_UPDATE_TOKEN

> **IMPORTANTE**: Este repositorio es privado. El updater **necesita** un token de acceso para consultar la API de GitHub.

Configurar en cada máquina cliente como variable de entorno del sistema:

```
FAQTURE_UPDATE_TOKEN=ghp_tu_token_aqui
```

El token necesita permisos `repo` (lectura de releases). Generarlo en:
GitHub > Settings > Developer settings > Personal access tokens

### Logs en Máquina Cliente

| Archivo | Ubicación | Contenido |
|---------|-----------|-----------|
| `logs/faqture.log` | Directorio de instalación | Todos los niveles |
| `logs/faqture_error.log` | Directorio de instalación | Solo errores |
| `service.log` | Directorio de instalación | stdout/stderr del servicio (NSSM) |
| `updater.log` | Directorio de instalación | Log del auto-updater |
