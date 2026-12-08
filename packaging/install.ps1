<#
.SYNOPSIS
    Installiert (oder entfernt) Belegarchiv für den aktuellen Benutzer – ohne Administratorrechte.

.DESCRIPTION
    Installation:
      * copies the built program folder (Belegarchiv.exe, belegarchiv-cli.exe,
        _internal\) to %LOCALAPPDATA%\Programs\Belegarchiv (a previous version
        there is replaced),
      * creates a desktop shortcut "Belegarchiv" (double-click opens the
        program; files dropped onto it open "Beleg erfassen"),
      * creates a "Senden an" entry "Belegarchiv" (right-click a file >
        Senden an > Belegarchiv).
    Running it again updates the installation (idempotent).

    -Uninstall removes the program folder and both shortcuts. The archive
    (the folder with the Belege) and the personal settings
    (%APPDATA%\Belegarchiv) are never touched.

    Safety: the target folder must be empty, not exist, or contain a previous
    Belegarchiv installation; a folder that looks like an archive (config.json
    + log\) is refused. Shortcuts are only removed if they point into the
    target folder.

.PARAMETER SourceDir
    Built program folder (default: the folder of this script if it contains
    Belegarchiv.exe, else ..\..\Belegarchiv-dev\dist\Belegarchiv).
.PARAMETER TargetDir
    Installation folder (default: %LOCALAPPDATA%\Programs\Belegarchiv).
.PARAMETER DesktopDir
    Folder for the desktop shortcut (default: the user's desktop).
.PARAMETER SendToDir
    Folder for the "Senden an" entry (default: the user's SendTo folder).
.PARAMETER Uninstall
    Remove program and shortcuts instead of installing.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File install.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$SourceDir = "",
    [string]$TargetDir = (Join-Path $env:LOCALAPPDATA "Programs\Belegarchiv"),
    [string]$DesktopDir = [Environment]::GetFolderPath("Desktop"),
    [string]$SendToDir = [Environment]::GetFolderPath("SendTo"),
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$ExeName = "Belegarchiv.exe"
$ShortcutName = "Belegarchiv.lnk"

function Get-FullPath([string]$Path) {
    return [System.IO.Path]::GetFullPath($Path)
}

function Test-IsArchive([string]$Path) {
    return (Test-Path (Join-Path $Path "config.json")) -and (Test-Path (Join-Path $Path "log"))
}

function Assert-SafeTarget([string]$Path) {
    $full = Get-FullPath $Path
    if ([System.IO.Path]::GetPathRoot($full).TrimEnd('\') -eq $full.TrimEnd('\')) {
        throw "Als Installationsordner ist kein Laufwerk erlaubt: $full"
    }
    if (Test-Path $full) {
        if (Test-IsArchive $full) {
            throw "Der Ordner $full enthält ein Belegarchiv. Dorthin wird nicht installiert."
        }
        $items = @(Get-ChildItem -LiteralPath $full -Force)
        if ($items.Count -gt 0 -and -not (Test-Path (Join-Path $full $ExeName))) {
            throw "Der Ordner $full ist nicht leer und enthält keine Belegarchiv-Installation. Abbruch."
        }
    }
    return $full
}

function Assert-NotRunning([string]$Folder) {
    $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -and $_.Path.StartsWith($Folder, [StringComparison]::OrdinalIgnoreCase)
    })
    if ($running.Count -gt 0) {
        throw "Belegarchiv läuft noch ($($running[0].Path)). Bitte zuerst das Programm schliessen."
    }
}

function New-Shortcut([string]$Folder, [string]$Target, [string]$Description) {
    if (-not (Test-Path $Folder)) { New-Item -ItemType Directory -Path $Folder -Force | Out-Null }
    $path = Join-Path $Folder $ShortcutName
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $Target
    $link.WorkingDirectory = Split-Path $Target
    $link.IconLocation = "$Target,0"
    $link.Description = $Description
    $link.Save()
    return $path
}

function Remove-OurShortcut([string]$Folder, [string]$InstallDir) {
    $path = Join-Path $Folder $ShortcutName
    if (-not (Test-Path $path)) { return }
    $shell = New-Object -ComObject WScript.Shell
    $target = $shell.CreateShortcut($path).TargetPath
    if ($target -and $target.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $path -Force
        Write-Host "Verknüpfung entfernt: $path"
    } else {
        Write-Host "Verknüpfung $path zeigt nicht auf $InstallDir und bleibt bestehen."
    }
}

$TargetDir = Assert-SafeTarget $TargetDir
$DesktopDir = Get-FullPath $DesktopDir
$SendToDir = Get-FullPath $SendToDir

if ($Uninstall) {
    Assert-NotRunning $TargetDir
    Remove-OurShortcut $DesktopDir $TargetDir
    Remove-OurShortcut $SendToDir $TargetDir
    if (Test-Path (Join-Path $TargetDir $ExeName)) {
        Remove-Item -LiteralPath $TargetDir -Recurse -Force
        Write-Host "Programm entfernt: $TargetDir"
    } elseif (Test-Path $TargetDir) {
        Write-Host "In $TargetDir ist keine Belegarchiv-Installation; nichts gelöscht."
    } else {
        Write-Host "Programm war nicht installiert ($TargetDir)."
    }
    Write-Host "Das Archiv und die Einstellungen (%APPDATA%\Belegarchiv) wurden nicht verändert."
    exit 0
}

if (-not $SourceDir) {
    if (Test-Path (Join-Path $PSScriptRoot $ExeName)) {
        $SourceDir = $PSScriptRoot
    } else {
        $SourceDir = Join-Path $PSScriptRoot "..\..\Belegarchiv-dev\dist\Belegarchiv"
    }
}
$SourceDir = Get-FullPath $SourceDir
if (-not (Test-Path (Join-Path $SourceDir $ExeName))) {
    throw "Im Quellordner $SourceDir fehlt $ExeName. Bitte zuerst packaging\build.ps1 ausführen."
}
if ($SourceDir.TrimEnd('\') -ieq $TargetDir.TrimEnd('\')) {
    throw "Quell- und Zielordner sind identisch: $TargetDir"
}

Assert-NotRunning $TargetDir
if (Test-Path $TargetDir) {
    # Replace a previous version completely (no stale library files).
    Remove-Item -LiteralPath $TargetDir -Recurse -Force
}
New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
Copy-Item -Path (Join-Path $SourceDir "*") -Destination $TargetDir -Recurse -Force
$exe = Join-Path $TargetDir $ExeName
Write-Host "Programm installiert: $exe"

$desktop = New-Shortcut $DesktopDir $exe "Belegarchiv – Belege archivieren (Dateien hierher ziehen)"
Write-Host "Desktop-Verknüpfung: $desktop"
$sendTo = New-Shortcut $SendToDir $exe "Beleg mit Belegarchiv erfassen"
Write-Host "Senden-an-Eintrag: $sendTo"
Write-Host "Fertig. Belegarchiv kann jetzt über die Desktop-Verknüpfung gestartet werden."
