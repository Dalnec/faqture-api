; Faqture Installer - Inno Setup Script
; Requires: nssm.exe in installer/bin/
; Build: ISCC.exe /DAPP_VERSION=x.y.z installer\installer.iss

#define MyAppName "Faqture"
#define MyAppPublisher "Dalnec"
#define MyAppURL "https://github.com/Dalnec/faqture-api"
#define MyAppExeName "faqture.exe"
#define MyServiceName "FaqtureServicio"
#define MyUpdaterExeName "updater.exe"
#define MyUpdaterTaskName "FaqtureUpdater"

; Version passed from CI via /DAPP_VERSION=x.y.z
#ifndef APP_VERSION
  #define APP_VERSION "0.0.0"
#endif

[Setup]
AppId={{B5E3A7D1-4F2C-4A8E-9D6B-1C3E5A7F9B2D}
AppName={#MyAppName}
AppVersion={#APP_VERSION}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=Faqture-{#APP_VERSION}-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
SetupIconFile=..\logo.ico
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
; Main application
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
; Updater
Source: "..\dist\{#MyUpdaterExeName}"; DestDir: "{app}"; Flags: ignoreversion
; NSSM service manager
Source: "bin\nssm.exe"; DestDir: "{app}"; Flags: ignoreversion
; Version file for updater
Source: "..\dist\version.txt"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
Name: "{app}\logs"; Permissions: users-modify
Name: "{group}"

[InstallDelete]
; Si se desactivó el acceso directo ([GUI] SHORTCUT = False o sin dashboard), se quita el de una instalación anterior
Type: files; Name: "{group}\Faqture Dashboard.url"; Check: not CrearAccesoDirecto
Type: files; Name: "{commondesktop}\Faqture Dashboard.url"; Check: not CrearAccesoDirecto

[INI]
; Accesos directos al dashboard (el servicio lo levanta en http://127.0.0.1:5555)
Filename: "{group}\Faqture Dashboard.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://127.0.0.1:5555"; Check: CrearAccesoDirecto
Filename: "{commondesktop}\Faqture Dashboard.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://127.0.0.1:5555"; Check: CrearAccesoDirecto

[UninstallDelete]
Type: files; Name: "{group}\Faqture Dashboard.url"
Type: files; Name: "{commondesktop}\Faqture Dashboard.url"

[Run]
; Install Faqture service via NSSM
Filename: "{app}\nssm.exe"; Parameters: "install {#MyServiceName} ""{app}\{#MyAppExeName}"""; StatusMsg: "Instalando servicio..."; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} AppDirectory ""{app}"""; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} AppParameters ""--gui"""; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} Start SERVICE_AUTO_START"; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} AppStdout ""{app}\service.log"""; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} AppStderr ""{app}\service.log"""; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} AppRotateFiles 1"; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "set {#MyServiceName} AppRotateBytes 5242880"; Flags: runhidden
; Start the service (only if checkbox is checked)
Filename: "{app}\nssm.exe"; Parameters: "start {#MyServiceName}"; StatusMsg: "Iniciando servicio..."; Flags: runhidden; Check: ShouldStartService
; Create scheduled task for auto-updater (every 6 hours)
Filename: "schtasks.exe"; Parameters: "/Create /TN ""{#MyUpdaterTaskName}"" /TR ""\22{app}\{#MyUpdaterExeName}\22"" /SC HOURLY /MO 6 /RU SYSTEM /F"; StatusMsg: "Configurando actualizador automatico..."; Flags: runhidden

[UninstallRun]
; Stop and remove service
Filename: "{app}\nssm.exe"; Parameters: "stop {#MyServiceName}"; Flags: runhidden
Filename: "{app}\nssm.exe"; Parameters: "remove {#MyServiceName} confirm"; Flags: runhidden
; Remove scheduled task
Filename: "schtasks.exe"; Parameters: "/Delete /TN ""{#MyUpdaterTaskName}"" /F"; Flags: runhidden

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
Type: files; Name: "{app}\service.log"
Type: files; Name: "{app}\updater.log"

[Code]
const
  // Valor que devuelve GetIniString cuando la clave no existe en config.ini.
  CLAVE_FALTANTE = '<<faltante>>';
  HORA_BACKUP_1 = '10:50:00';
  HORA_BACKUP_2 = '17:30:00';

var
  // DB connection page
  DBPage: TInputQueryWizardPage;
  // Backup page
  BackupPage: TInputQueryWizardPage;
  BackupEnabled: TNewCheckBox;
  BackupDrive: TNewCheckBox;
  // Main processes page
  ProcPage: TInputQueryWizardPage;
  ProcDocCheck: TNewCheckBox;
  ProcAnulCheck: TNewCheckBox;
  ProcNcrediCheck: TNewCheckBox;
  ProcNventasCheck: TNewCheckBox;
  ProcGuiaCheck: TNewCheckBox;
  // Options page
  OptPage: TInputQueryWizardPage;
  DebugCheck: TNewCheckBox;
  SSLCheck: TNewCheckBox;
  ProveedorLabel: TNewStaticText;
  ProveedorLegacy: TNewRadioButton;
  ProveedorFaqture: TNewRadioButton;
  // Dashboard page
  GuiPage: TWizardPage;
  GuiDashboardCheck: TNewCheckBox;
  GuiAccesoCheck: TNewCheckBox;
  GuiNota: TNewStaticText;
  // Clave del dashboard
  ClavePage: TInputQueryWizardPage;
  // Backend (monitoreo central) page
  BackendPage: TInputQueryWizardPage;
  // Final page
  StartServiceCheck: TNewCheckBox;
  // config.ini existente ya cargado en las páginas (instalación sobre una anterior)
  ConfigCargado: Boolean;

{ ---------------------------------------------------------------- config.ini }

function ConfigPath: String;
begin
  Result := ExpandConstant('{app}\config.ini');
end;

function BoolToStr(Value: Boolean): String;
begin
  if Value then
    Result := 'True'
  else
    Result := 'False';
end;

function IniTexto(const Seccion, Clave, Default: String): String;
begin
  Result := GetIniString(Seccion, Clave, CLAVE_FALTANTE, ConfigPath);
  if Result = CLAVE_FALTANTE then
    Result := Default
  else
    Result := Trim(Result);
end;

function IniBool(const Seccion, Clave: String; Default: Boolean): Boolean;
var
  Valor: String;
begin
  Valor := Lowercase(IniTexto(Seccion, Clave, ''));
  if Valor = '' then
    Result := Default
  else
    Result := (Valor = 'true') or (Valor = '1') or (Valor = 'yes') or (Valor = 'on');
end;

{ Escribe una clave sin tocar el resto del archivo (claves extra y comentarios se conservan).
  En una actualización silenciosa (updater) nunca cambia un valor que el cliente ya tiene:
  solo agrega las claves nuevas con su valor por defecto. }
procedure EscribirClave(const Seccion, Clave, Valor: String);
begin
  if WizardSilent and (GetIniString(Seccion, Clave, CLAVE_FALTANTE, ConfigPath) <> CLAVE_FALTANTE) then
    exit;
  SetIniString(Seccion, Clave, Valor, ConfigPath);
end;

{ Instalación sobre una anterior: muestra en las páginas los valores actuales de config.ini. }
procedure CargarConfigExistente;
begin
  if ConfigCargado or not FileExists(ConfigPath) then
    exit;
  ConfigCargado := True;

  DBPage.Values[0] := IniTexto('BASE', 'DB_HOST', DBPage.Values[0]);
  DBPage.Values[1] := IniTexto('BASE', 'DB_PORT', DBPage.Values[1]);
  DBPage.Values[2] := IniTexto('BASE', 'DB_NAME', DBPage.Values[2]);
  DBPage.Values[3] := IniTexto('BASE', 'DB_USER', DBPage.Values[3]);
  DBPage.Values[4] := IniTexto('BASE', 'DB_PASS', DBPage.Values[4]);

  BackupPage.Values[0] := IniTexto('BACKUP', 'BU_NAME', BackupPage.Values[0]);
  BackupPage.Values[1] := IniTexto('BACKUP', 'BU_TIME', BackupPage.Values[1]);
  BackupPage.Values[2] := IniTexto('BACKUP', 'BU_TIME2', BackupPage.Values[2]);
  { Ventana antigua (a cualquier hora): el servicio ya la interpreta como las horas por defecto. }
  if (Pos('00:00', BackupPage.Values[1]) = 1) and (Pos('23:59', BackupPage.Values[2]) = 1) then begin
    BackupPage.Values[1] := HORA_BACKUP_1;
    BackupPage.Values[2] := HORA_BACKUP_2;
  end;
  BackupEnabled.Checked := IniBool('BACKUP', 'BU_STATE', BackupEnabled.Checked);
  BackupDrive.Checked := IniBool('BACKUP', 'BU_DRIVE', BackupDrive.Checked);

  ProcDocCheck.Checked := IniBool('MAIN', 'M_DOC', ProcDocCheck.Checked);
  ProcAnulCheck.Checked := IniBool('MAIN', 'M_ANUL', ProcAnulCheck.Checked);
  ProcNcrediCheck.Checked := IniBool('MAIN', 'M_NCREDI', ProcNcrediCheck.Checked);
  ProcNventasCheck.Checked := IniBool('MAIN', 'M_NVENTAS', ProcNventasCheck.Checked);
  ProcGuiaCheck.Checked := IniBool('MAIN', 'M_GUIA', ProcGuiaCheck.Checked);

  OptPage.Values[0] := IniTexto('MODELS', 'DATE_HEADER', OptPage.Values[0]);
  DebugCheck.Checked := IniBool('APP', 'DEBUG', DebugCheck.Checked);
  SSLCheck.Checked := IniBool('API', 'SSL_VERIFY', SSLCheck.Checked);
  if Lowercase(IniTexto('API', 'PROVIDER', 'legacy')) = 'faqture' then
    ProveedorFaqture.Checked := True
  else
    ProveedorLegacy.Checked := True;

  GuiDashboardCheck.Checked := IniBool('GUI', 'DASHBOARD', GuiDashboardCheck.Checked);
  GuiAccesoCheck.Checked := IniBool('GUI', 'SHORTCUT', GuiAccesoCheck.Checked);

  BackendPage.Values[0] := IniTexto('BACKEND', 'BACKEND_URL', BackendPage.Values[0]);
  BackendPage.Values[1] := IniTexto('CLIENT', 'CLIENT_NAME', BackendPage.Values[1]);
  BackendPage.Values[2] := IniTexto('BACKEND', 'POLL_INTERVAL', BackendPage.Values[2]);
end;

procedure GuardarConfig;
var
  Cabecera: TArrayOfString;
  Proveedor: String;
begin
  if not FileExists(ConfigPath) then begin
    SetArrayLength(Cabecera, 2);
    Cabecera[0] := '; config.ini - Faqture Configuration';
    Cabecera[1] := '; Generado por el instalador. Al actualizar se conservan los valores existentes.';
    SaveStringsToFile(ConfigPath, Cabecera, False);
  end;

  EscribirClave('BASE', 'DB_HOST', DBPage.Values[0]);
  EscribirClave('BASE', 'DB_PORT', DBPage.Values[1]);
  EscribirClave('BASE', 'DB_NAME', DBPage.Values[2]);
  EscribirClave('BASE', 'DB_USER', DBPage.Values[3]);
  EscribirClave('BASE', 'DB_PASS', DBPage.Values[4]);

  EscribirClave('BACKUP', 'BU_NAME', BackupPage.Values[0]);
  EscribirClave('BACKUP', 'BU_STATE', BoolToStr(BackupEnabled.Checked));
  EscribirClave('BACKUP', 'BU_DRIVE', BoolToStr(BackupDrive.Checked));
  EscribirClave('BACKUP', 'BU_TIME', Trim(BackupPage.Values[1]));
  EscribirClave('BACKUP', 'BU_TIME2', Trim(BackupPage.Values[2]));

  EscribirClave('MAIN', 'M_DOC', BoolToStr(ProcDocCheck.Checked));
  EscribirClave('MAIN', 'M_ANUL', BoolToStr(ProcAnulCheck.Checked));
  EscribirClave('MAIN', 'M_NCREDI', BoolToStr(ProcNcrediCheck.Checked));
  EscribirClave('MAIN', 'M_NVENTAS', BoolToStr(ProcNventasCheck.Checked));
  EscribirClave('MAIN', 'M_GUIA', BoolToStr(ProcGuiaCheck.Checked));

  EscribirClave('MODELS', 'DATE_HEADER', OptPage.Values[0]);
  EscribirClave('APP', 'DEBUG', BoolToStr(DebugCheck.Checked));

  if ProveedorFaqture.Checked then
    Proveedor := 'faqture'
  else
    Proveedor := 'legacy';
  EscribirClave('API', 'PROVIDER', Proveedor);
  EscribirClave('API', 'SSL_VERIFY', BoolToStr(SSLCheck.Checked));

  EscribirClave('BACKEND', 'BACKEND_URL', Trim(BackendPage.Values[0]));
  EscribirClave('BACKEND', 'POLL_INTERVAL', Trim(BackendPage.Values[2]));
  EscribirClave('CLIENT', 'CLIENT_NAME', Trim(BackendPage.Values[1]));

  EscribirClave('GUI', 'DASHBOARD', BoolToStr(GuiDashboardCheck.Checked));
  EscribirClave('GUI', 'SHORTCUT', BoolToStr(GuiAccesoCheck.Checked));
end;

{ Acceso directo "Faqture Dashboard": solo si el dashboard está activo. En una actualización
  silenciosa manda lo que ya dice config.ini (el asistente no se mostró). }
function CrearAccesoDirecto: Boolean;
begin
  if WizardSilent and FileExists(ConfigPath) then
    Result := IniBool('GUI', 'DASHBOARD', True) and IniBool('GUI', 'SHORTCUT', True)
  else
    Result := GuiDashboardCheck.Checked and GuiAccesoCheck.Checked;
end;

{ ---------------------------------------------------------------- asistente }

{ Sin dashboard no tiene sentido el acceso directo. }
procedure AlCambiarDashboard(Sender: TObject);
begin
  GuiAccesoCheck.Enabled := GuiDashboardCheck.Checked;
  if not GuiDashboardCheck.Checked then
    GuiAccesoCheck.Checked := False;
end;

function NuevoCheck(Page: TWizardPage; const Caption: String; Top: Integer; Checked: Boolean): TNewCheckBox;
begin
  Result := TNewCheckBox.Create(Page.Surface);
  Result.Parent := Page.Surface;
  Result.Left := ScaleX(20);
  Result.Top := Top;
  Result.Width := ScaleX(400);
  Result.Caption := Caption;
  Result.Checked := Checked;
end;

procedure InitializeWizard;
begin
  // === Page 1: Database connection ===
  DBPage := CreateInputQueryPage(wpSelectDir,
    'Conexión a Base de Datos',
    'Configure la conexión a PostgreSQL',
    'La contraseña se guardará localmente en config.ini.');
  DBPage.Add('Servidor (DB_HOST):', False);
  DBPage.Add('Puerto (DB_PORT):', False);
  DBPage.Add('Base de datos (DB_NAME):', False);
  DBPage.Add('Usuario (DB_USER):', False);
  DBPage.Add('Contraseña (DB_PASS):', True);
  DBPage.Values[0] := '127.0.0.1';
  DBPage.Values[1] := '5432';
  DBPage.Values[2] := 'BD_Comercial';
  DBPage.Values[3] := 'comercial';
  DBPage.Values[4] := 'comercial';

  // === Page 2: Backup ===
  BackupPage := CreateInputQueryPage(DBPage.ID,
    'Configuración de Backup',
    'Backup automático de la base de datos',
    'Se hacen dos backups al día (pg_dump). Si el equipo estaba apagado, se hace al encenderlo.');
  BackupPage.Add('Nombre del backup (BU_NAME):', False);
  BackupPage.Add('Primer backup, HH:MM (BU_TIME):', False);
  BackupPage.Add('Segundo backup, HH:MM (BU_TIME2):', False);
  BackupPage.Values[0] := 'FaqtureBackup';
  BackupPage.Values[1] := HORA_BACKUP_1;
  BackupPage.Values[2] := HORA_BACKUP_2;
  BackupEnabled := NuevoCheck(BackupPage, 'Habilitar backup automático (BU_STATE)',
    BackupPage.Edits[2].Top + ScaleY(30), False);
  BackupDrive := NuevoCheck(BackupPage, 'Copia en Google Drive de TSI, requiere su aprobación (BU_DRIVE)',
    BackupEnabled.Top + ScaleY(25), False);

  // === Page 3: Processes ===
  ProcPage := CreateInputQueryPage(BackupPage.ID,
    'Procesos Habilitados',
    'Seleccione qué procesos ejecutar en cada ciclo',
    'Solo los procesos marcados se ejecutarán automáticamente.');
  ProcDocCheck := NuevoCheck(ProcPage, 'Enviar facturas/boletas (M_DOC)', ScaleY(10), True);
  ProcAnulCheck := NuevoCheck(ProcPage, 'Enviar anulaciones (M_ANUL)', ProcDocCheck.Top + ScaleY(25), False);
  ProcNcrediCheck := NuevoCheck(ProcPage, 'Enviar notas de crédito (M_NCREDI)', ProcAnulCheck.Top + ScaleY(25), False);
  ProcNventasCheck := NuevoCheck(ProcPage, 'Enviar notas de venta (M_NVENTAS)', ProcNcrediCheck.Top + ScaleY(25), False);
  ProcGuiaCheck := NuevoCheck(ProcPage, 'Enviar guías de remisión (M_GUIA)', ProcNventasCheck.Top + ScaleY(25), False);

  // === Page 4: Options ===
  OptPage := CreateInputQueryPage(ProcPage.ID,
    'Opciones de Aplicación',
    'Proveedor de envío y configuración avanzada',
    'La URL y el token del proveedor se configuran en la tabla empresa o en el dashboard (/empresa).');
  OptPage.Add('Fecha filtro (DATE_HEADER):', False);
  OptPage.Values[0] := '2025-01-01';

  ProveedorLabel := TNewStaticText.Create(OptPage.Surface);
  ProveedorLabel.Parent := OptPage.Surface;
  ProveedorLabel.Left := ScaleX(0);
  ProveedorLabel.Top := OptPage.Edits[0].Top + ScaleY(30);
  ProveedorLabel.Caption := 'Proveedor de envío (PROVIDER):';

  ProveedorLegacy := TNewRadioButton.Create(OptPage.Surface);
  ProveedorLegacy.Parent := OptPage.Surface;
  ProveedorLegacy.Left := ScaleX(20);
  ProveedorLegacy.Top := ProveedorLabel.Top + ScaleY(20);
  ProveedorLegacy.Width := ScaleX(400);
  ProveedorLegacy.Caption := 'Sistema anterior (legacy)';
  ProveedorLegacy.Checked := True;

  ProveedorFaqture := TNewRadioButton.Create(OptPage.Surface);
  ProveedorFaqture.Parent := OptPage.Surface;
  ProveedorFaqture.Left := ScaleX(20);
  ProveedorFaqture.Top := ProveedorLegacy.Top + ScaleY(22);
  ProveedorFaqture.Width := ScaleX(400);
  ProveedorFaqture.Caption := 'Faqture directo (https://<tenant>.faqture.com/api)';

  DebugCheck := NuevoCheck(OptPage, 'Modo debug (DEBUG) — logs detallados',
    ProveedorFaqture.Top + ScaleY(32), False);
  SSLCheck := NuevoCheck(OptPage, 'Verificar certificados SSL del API legacy (SSL_VERIFY)',
    DebugCheck.Top + ScaleY(25), False);

  // === Page 5: Dashboard ===
  GuiPage := CreateCustomPage(OptPage.ID,
    'Dashboard',
    'Panel web para ver el estado del envío, documentos y anulaciones');
  GuiDashboardCheck := NuevoCheck(GuiPage, 'Iniciar el dashboard con el servicio (DASHBOARD)', ScaleY(10), True);
  GuiAccesoCheck := NuevoCheck(GuiPage, 'Crear acceso directo "Faqture Dashboard" en el escritorio y el menú Inicio (SHORTCUT)',
    GuiDashboardCheck.Top + ScaleY(25), True);
  GuiAccesoCheck.Width := ScaleX(410);
  GuiDashboardCheck.OnClick := @AlCambiarDashboard;
  GuiNota := TNewStaticText.Create(GuiPage.Surface);
  GuiNota.Parent := GuiPage.Surface;
  GuiNota.Left := ScaleX(20);
  GuiNota.Top := GuiAccesoCheck.Top + ScaleY(35);
  GuiNota.Width := ScaleX(400);
  GuiNota.WordWrap := True;
  GuiNota.Caption := 'El dashboard se abre en el navegador en http://127.0.0.1:5555 (solo desde este equipo).';

  // === Page 6: Clave del dashboard ===
  ClavePage := CreateInputQueryPage(GuiPage.ID,
    'Clave del dashboard',
    'Protege las acciones del técnico: cambiar credenciales, reenviar, pausar, respaldar y ver logs',
    'Ver el estado no pide clave. Si ya hay una clave y deja ambos campos vacíos, se conserva. ' +
    'Se puede cambiar luego con "faqture.exe --clave" como administrador.');
  ClavePage.Add('Clave (mínimo 6 caracteres):', True);
  ClavePage.Add('Repita la clave:', True);

  // === Page 7: Monitoreo central ===
  BackendPage := CreateInputQueryPage(ClavePage.ID,
    'Monitoreo Central',
    'Panel central de errores, pausa remota y cambio remoto de credenciales',
    'Deje BACKEND_URL vacío para no reportar al panel.');
  BackendPage.Add('URL del panel (BACKEND_URL):', False);
  BackendPage.Add('Nombre del cliente en el panel (CLIENT_NAME):', False);
  BackendPage.Add('Consultar el panel cada N segundos (POLL_INTERVAL):', False);
  BackendPage.Values[0] := 'https://faqtureapi.tsifactur.com';
  BackendPage.Values[1] := GetComputerNameString;
  BackendPage.Values[2] := '300';

  // === Final page: Start service checkbox ===
  StartServiceCheck := TNewCheckBox.Create(WizardForm);
  StartServiceCheck.Parent := WizardForm.FinishedPage;
  StartServiceCheck.Left := ScaleX(20);
  StartServiceCheck.Top := ScaleY(120);
  StartServiceCheck.Width := ScaleX(400);
  StartServiceCheck.Caption := 'Iniciar servicio FaqtureServicio ahora';
  StartServiceCheck.Checked := True;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  // {app} ya está definido después de elegir la carpeta: si hay config.ini, se muestran sus valores.
  if CurPageID = DBPage.ID then
    CargarConfigExistente;
  if CurPageID = GuiPage.ID then
    GuiAccesoCheck.Enabled := GuiDashboardCheck.Checked;
end;

function ShouldStartService: Boolean;
begin
  Result := StartServiceCheck.Checked;
end;

function EsNumero(const Valor: String): Boolean;
var
  I: Integer;
begin
  Result := Length(Valor) > 0;
  for I := 1 to Length(Valor) do
    if (Valor[I] < '0') or (Valor[I] > '9') then
      Result := False;
end;

{ HH:MM o HH:MM:SS, igual que base/backup/backup.py. }
function EsHora(const Valor: String): Boolean;
begin
  Result := ((Length(Valor) = 5) or (Length(Valor) = 8)) and (Valor[3] = ':')
    and EsNumero(Copy(Valor, 1, 2)) and EsNumero(Copy(Valor, 4, 2));
  if Result then
    Result := (StrToInt(Copy(Valor, 1, 2)) < 24) and (StrToInt(Copy(Valor, 4, 2)) < 60);
  if Result and (Length(Valor) = 8) then begin
    Result := (Valor[6] = ':') and EsNumero(Copy(Valor, 7, 2));
    if Result then
      Result := StrToInt(Copy(Valor, 7, 2)) < 60;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Url: String;
begin
  Result := True;
  if CurPageID = DBPage.ID then begin
    if DBPage.Values[2] = '' then begin
      MsgBox('Debe ingresar el nombre de la base de datos.', mbError, MB_OK);
      Result := False;
    end else if DBPage.Values[4] = '' then begin
      MsgBox('Debe ingresar la contraseña de la base de datos.', mbError, MB_OK);
      Result := False;
    end;
  end else if CurPageID = BackupPage.ID then begin
    if not (EsHora(Trim(BackupPage.Values[1])) and EsHora(Trim(BackupPage.Values[2]))) then begin
      MsgBox('Las horas de backup deben tener el formato HH:MM, por ejemplo 10:50.', mbError, MB_OK);
      Result := False;
    end;
  end else if CurPageID = ClavePage.ID then begin
    if (ClavePage.Values[0] = '') and (ClavePage.Values[1] = '') then begin
      if IniTexto('GUI', 'CLAVE_HASH', '') = '' then
        Result := MsgBox('Sin clave, las acciones del dashboard quedarán bloqueadas hasta definirla con ' +
          '"faqture.exe --clave". ¿Continuar sin clave?', mbConfirmation, MB_YESNO) = IDYES;
    end else if ClavePage.Values[0] <> ClavePage.Values[1] then begin
      MsgBox('Las claves no coinciden.', mbError, MB_OK);
      Result := False;
    end else if Length(ClavePage.Values[0]) < 6 then begin
      MsgBox('La clave debe tener al menos 6 caracteres.', mbError, MB_OK);
      Result := False;
    end;
  end else if CurPageID = BackendPage.ID then begin
    Url := Lowercase(Trim(BackendPage.Values[0]));
    if (Url <> '') and (Pos('http://', Url) <> 1) and (Pos('https://', Url) <> 1) then begin
      MsgBox('BACKEND_URL debe empezar con http:// o https:// (o quedar vacío).', mbError, MB_OK);
      Result := False;
    end else if not EsNumero(Trim(BackendPage.Values[2])) then begin
      MsgBox('POLL_INTERVAL debe ser un número de segundos.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

{ Guarda el hash de la clave del dashboard con el propio faqture.exe (config.ini solo guarda el hash).
  La clave pasa por un archivo en la carpeta temporal del instalador, que se borra enseguida. En modo silencioso no se
  muestra la página: la clave existente no se toca. }
procedure GuardarClaveDashboard;
var
  Archivo: String;
  Lineas: TArrayOfString;
  Codigo: Integer;
begin
  if WizardSilent or (ClavePage.Values[0] = '') then
    exit;
  Archivo := ExpandConstant('{tmp}\clave_dashboard.txt');
  SetArrayLength(Lineas, 1);
  Lineas[0] := ClavePage.Values[0];
  if not SaveStringsToUTF8File(Archivo, Lineas, False) then
    Codigo := -1
  else if not Exec(ExpandConstant('{app}\{#MyAppExeName}'), '--clave-desde "' + Archivo + '"',
                   ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Codigo) then
    Codigo := -1;
  DeleteFile(Archivo);
  if Codigo <> 0 then
    MsgBox('No se pudo guardar la clave del dashboard. Defínala luego con "faqture.exe --clave" ' +
      'en una consola como administrador.', mbError, MB_OK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    GuardarConfig;
    GuardarClaveDashboard;
  end;
end;
