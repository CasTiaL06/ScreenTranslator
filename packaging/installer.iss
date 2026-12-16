; Inno Setup 6 script.  Compile with:  ISCC.exe /DAppVersion=0.2.1 packaging\installer.iss
#ifndef AppVersion
  #define AppVersion "0.2.1"
#endif
[Setup]
AppId={{6B0F7C2E-5C71-4E43-9B27-3F1D0E9A51C4}
AppName=Screen Translator
AppVersion={#AppVersion}
AppPublisher=Screen Translator
DefaultDirName={autopf}\ScreenTranslator
DefaultGroupName=Screen Translator
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=ScreenTranslator-v{#AppVersion}-win-x64-Setup
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\ScreenTranslator.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start Screen Translator when &Windows starts"; Flags: unchecked

[Files]
Source: "..\dist\ScreenTranslator\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Screen Translator"; Filename: "{app}\ScreenTranslator.exe"
Name: "{autodesktop}\Screen Translator"; Filename: "{app}\ScreenTranslator.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ScreenTranslator"; \
  ValueData: """{app}\ScreenTranslator.exe"" --minimized"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\ScreenTranslator.exe"; Description: "Launch Screen Translator"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  rc: Integer;
  purge: Boolean;
begin
  if CurUninstallStep = usUninstall then
<<<<<<< HEAD
  begin
    // A silent / very silent uninstall (CI, scripted removal) must NEVER wait for a click and must keep the
    // user's settings and API key. Only an interactive uninstall asks (default answer: No).
    if UninstallSilent then
      purge := False
    else
      purge := MsgBox('Also remove your saved settings and the stored API key?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if purge then
=======
    if MsgBox('Also remove your saved settings and the stored API key?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
>>>>>>> 7b14e79eff80aefc71a3df42d143a88a40e71e43
    begin
      DelTree(ExpandConstant('{%USERPROFILE}\.screen_translator'), True, True, True);
      Exec('cmdkey.exe', '/delete:ScreenTranslator/gemini_api_key', '', SW_HIDE, ewWaitUntilTerminated, rc);
      Exec('cmdkey.exe', '/delete:ScreenTranslator/libretranslate_api_key', '', SW_HIDE, ewWaitUntilTerminated, rc);
    end;
  end;
end;
