# Crea un acceso directo "PoGo Automation" en el Escritorio (y en el menú Inicio)
# que abre la GUI sin ventana de consola.
#   powershell -ExecutionPolicy Bypass -File gui\create-shortcut.ps1

$ErrorActionPreference = 'Stop'
$gui = $PSScriptRoot
$electron = Join-Path $gui 'node_modules\electron\dist\electron.exe'
if (-not (Test-Path $electron)) {
    throw "No encontré $electron. Corré 'npm install' en la carpeta gui primero."
}

$targets = @(
    [Environment]::GetFolderPath('Desktop'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) '')
)

$shell = New-Object -ComObject WScript.Shell
foreach ($dir in $targets) {
    $lnk = Join-Path $dir 'PoGo Automation.lnk'
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $electron
    $s.Arguments = "`"$gui`""
    $s.WorkingDirectory = $gui
    $s.IconLocation = (Join-Path $gui 'assets\icon.ico') + ',0'
    $s.Description = 'Correr los programas de pogo-master-automation'
    $s.Save()
    Write-Output "Creado: $lnk"
}
