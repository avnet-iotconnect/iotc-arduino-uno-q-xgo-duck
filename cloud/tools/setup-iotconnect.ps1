# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.
#
# Connects an XGO-Duck to /IOTCONNECT over SSH, from Windows. See docs/iotconnect.md.
#
#   .\setup-iotconnect.ps1 cert -Duid MYUNIQUEID [-Board HOST] [-User USER] [-AppDir DIR]
#   .\setup-iotconnect.ps1 install -Config iotcDeviceConfig.json [-Board HOST] [-User USER] [-AppDir DIR]
#   .\setup-iotconnect.ps1 status [-Board HOST] [-User USER] [-AppDir DIR]

param(
    [Parameter(Mandatory = $true, Position = 0)][ValidateSet("cert", "install", "status")][string]$Step,
    [string]$Board = "arduino.local",
    [string]$User = "arduino",
    [string]$Duid,
    [string]$Config,
    [string]$AppDir = ""
)

$ErrorActionPreference = "Stop"
$BoardScript = Join-Path $PSScriptRoot "board-iotconnect.sh"
$Target = "$User@$Board"
$SshOpts = @("-o", "StrictHostKeyChecking=accept-new")
if ($AppDir -and $AppDir -notmatch "^[A-Za-z0-9/._-]+$") { throw "The App folder can only contain letters, numbers and / . _ -" }

# Windows PowerShell can't redirect a file into a native command's input, so the board script
# goes through cmd. Its CRLF line endings are stripped on the board.
function Invoke-BoardScript([string]$Arguments) {
    cmd /c "ssh $($SshOpts -join ' ') $Target `"tr -d '\r' | bash -s -- $Arguments`" < `"$BoardScript`""
    if ($LASTEXITCODE -ne 0) {
        throw "The board reported an error (exit code $LASTEXITCODE)."
    }
}

if ($Step -eq "cert") {
    if (-not $Duid) { throw "-Duid is required." }
    if ($Duid -notmatch "^[A-Za-z0-9-]+$") { throw "The Unique ID can only contain letters, numbers and hyphens." }
    Write-Host "Connecting to $Target. Enter the board's password if asked."
    Invoke-BoardScript "cert '$Duid' '$AppDir'"
    exit
}

if ($Step -eq "status") {
    Invoke-BoardScript "status '$AppDir'"
    exit
}

if (-not $Config) { throw "-Config is required." }
$ConfigPath = (Resolve-Path $Config).Path
Write-Host "Copying $Config to $Target. Enter the board's password if asked."
scp @SshOpts -q $ConfigPath "${Target}:/tmp/xgoduck-iotcDeviceConfig.json"
if ($LASTEXITCODE -ne 0) { throw "Copying to the board failed." }
Write-Host "Installing. Enter the board's password again if asked."
Invoke-BoardScript "config /tmp/xgoduck-iotcDeviceConfig.json '$AppDir'"
