# Faqture API

Sistema de procesamiento continuo de comprobantes electrónicos (facturas, boletas, notas de crédito, notas de venta y guías de remisión) para SUNAT. Lee documentos desde una base de datos PostgreSQL local, los envía a un API externo y actualiza el estado de declaración.

## Requisitos

- Python >= 3.12,<3.14
- PostgreSQL
- `pg_dump` disponible en PATH (para backups)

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
BU_DRIVE = False         ; copia en el Google Drive de TSI
BU_TIME = 10:50          ; primer backup del día
BU_TIME2 = 17:30         ; segundo backup del día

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
CLAVE_HASH = ...   ; hash scrypt de la clave del técnico (no se escribe a mano)
```

`SHORTCUT` se aplica al instalar o actualizar: con `False` (o con `DASHBOARD = False`) el instalador no crea el acceso directo y borra el de una instalación anterior.

- **Inicio**: arriba, una franja dice "Todo en orden" o lista lo que hay que atender, cada aviso con su acción (comprobantes con error, pendientes de más de 1 h, envío cortado o pausado, BD o panel sin respuesta, copia local de más de 26 h, copia que no sube a Drive). Debajo, el envío, los conteos de comprobantes y bajas, el backup (cada horario con fecha, tamaño y estado en Drive) y la instalación. Se actualiza sola cada 15 s.
- **Acciones**: pausar el envío en esta PC (30 min, 2 h, 8 h o hasta reanudar; se guarda en `pausa_local.json` y sobrevive a un reinicio; los backups siguen), hacer un backup ahora (reemplaza la copia del último horario y cuenta como hecho), reintentar la subida a Drive y probar conexiones (BD, proveedor, panel y sistema de backups, sin enviar nada).
- **Documentos**: listas por tipo con filtro por estado; reenvío de documentos en `ERROR`/`PENDIENTE`; en **Anulados**, el estado de la baja, su observación y las acciones de consulta y nueva baja.
- **Logs**: final de `faqture.log` o `faqture_error.log`, con filtro por nivel y texto, y descarga del archivo.
- **Configuración**: URL y token del proveedor (con avisos si no corresponden al `PROVIDER`) y un resumen de solo lectura de `config.ini`.

### Clave del técnico

Ver el estado es libre. Cambiar credenciales, reenviar, cambiar estados, pausar, respaldar y ver los logs piden la clave; la sesión se cierra tras 15 minutos sin uso, al cerrar el navegador o al reiniciar el servicio. Tras 5 claves erradas el ingreso se bloquea 5 minutos. Las peticiones que cambian algo llevan un token CSRF y deben venir del propio `127.0.0.1`, así una página web abierta en la PC no puede dispararlas.

La clave se define en el instalador (página **Clave del dashboard**) o, como administrador, con:

```bat
"C:\Program Files\Faqture\faqture.exe" --clave
```

`config.ini` guarda solo su hash (`[GUI] CLAVE_HASH`). Cambiarla cierra las sesiones abiertas y no requiere reiniciar el servicio. Sin clave definida (por ejemplo, tras una actualización silenciosa de una versión anterior), las acciones quedan bloqueadas hasta definirla.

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

El backup de la BD corre en un hilo aparte (ver abajo).

## Backup de Base de Datos

Dos backups al día, a las horas `BU_TIME` y `BU_TIME2`, con copia opcional en el Google Drive de TSI.

```
pg_dump → gzip → BU_NAME_1.backup.gz (BU_TIME) / BU_NAME_2.backup.gz (BU_TIME2) → Google Drive (opcional)
```

```ini
[BACKUP]
BU_NAME = MiBackup              ; nombre base de los archivos
BU_STATE = True                 ; habilitar backups
BU_DRIVE = True                 ; copia en Google Drive
BU_TIME = 10:50                 ; primer backup (HH:MM o HH:MM:SS)
BU_TIME2 = 17:30                ; segundo backup
```

- Se conserva **una copia por horario**, que se sobrescribe cada día. Si `pg_dump` falla, la anterior queda intacta y se reintenta cada 15 min.
- Si la PC estaba apagada a la hora indicada, se hace **un** backup al encenderla.
- Corre en un hilo aparte: no frena el envío de comprobantes ni se detiene con la pausa remota.
- Con las dos horas iguales se hace un solo backup. Con una hora inválida se desactiva y queda el error en el log.
- `BU_TIME`/`BU_TIME2` antes eran una ventana. El par antiguo `00:00:00` / `23:59:00` se interpreta como 10:50 y 17:30.
- `backup_estado.json` recuerda el último horario atendido y las subidas pendientes.

### Copia en Google Drive

No hay credenciales de Google en la PC. El sistema del cliente comprueba el permiso y entrega una URL temporal; el archivo va directo a Google y al final se verifican tamaño y MD5.

| `PROVIDER` | Quién entrega la URL | Cómo lo habilita TSI (una sola vez) |
|---|---|---|
| `legacy` | Panel central (`BACKEND_URL`) | Panel → Monitoreo de Errores → Backups → Aprobar. La huella debe coincidir con la del dashboard local |
| `faqture` | Faqture del cliente (URL y token de `comercial.empresa`) | Faqture → acceso API de la empresa → permiso "Backups" |

Mientras no esté habilitado se conserva la copia local y se vuelve a preguntar cada 30 min. Los cortes de internet se reanudan desde donde quedaron.

`client_key.txt` identifica a esta instalación ante el panel legacy. Si se pierde, se genera otra y TSI debe aprobarla de nuevo. No versionar ni copiar entre equipos.

### Restaurar

```bash
gunzip MiBackup_1.backup.gz
pg_restore -h 127.0.0.1 -U postgres -d BASE_NUEVA MiBackup_1.backup
```

### Ejecución manual

```python
from base.backup.backup import crear_backup
crear_backup(numero=1)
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
│   │   ├── backup.py                # Horarios y copia local (pg_dump + gzip)
│   │   ├── servicio.py              # Hilo de backups y reintentos
│   │   └── subida.py                # Copia remota en Google Drive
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
├── gui/                             # Bandeja del sistema y dashboard web (seguridad.py: clave y CSRF)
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
4. base/comercial/db.py persiste el resultado según el tipo. Los errores clasificados se reportan al backend. El backup PostgreSQL corre en su propio hilo (base/backup/servicio.py).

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
   | Clave del dashboard | `[GUI]` CLAVE_HASH (la escribe `faqture.exe --clave-desde`; vacía conserva la actual) |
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
