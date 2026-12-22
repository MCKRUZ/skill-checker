# Builds the skillcheck desktop app for this machine only (version 1.0 will bring an installer instead).
# Run from the skillcheck folder:  powershell -ExecutionPolicy Bypass -File scripts\build-app.ps1 [-Shortcut]
# The app runs its engine from this repo's .venv, so engine (Python) changes need no rebuild; screen changes do.
# -Shortcut also puts skillcheck in the Start menu.
param([switch]$Shortcut)
$ErrorActionPreference = "Stop"

$root = (Resolve-Path "$PSScriptRoot\..").Path
$exe = "$root\app\src-tauri\target\release\skillcheck.exe"

if (Get-Process skillcheck -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) {
    throw "skillcheck is open. Close it first: Windows won't let the build replace a running program."
}

# A third of the processor cores, so the machine stays usable while it builds.
$env:CARGO_BUILD_JOBS = [string][Math]::Max(1, [int]([Environment]::ProcessorCount / 3))

Push-Location "$root\app"
try {
    npx tauri build --no-bundle
    if ($LASTEXITCODE) { throw "The build failed (exit code $LASTEXITCODE)." }
} finally {
    Pop-Location
}
if (-not (Test-Path $exe)) { throw "The build finished, but $exe is missing." }
Write-Host "Built: $exe"

if ($Shortcut) {
    $link = Join-Path ([Environment]::GetFolderPath("Programs")) "skillcheck.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($link)
    $s.TargetPath = $exe
    $s.WorkingDirectory = Split-Path $exe
    $s.Description = "skillcheck"
    $s.Save()
    Write-Host "Start-menu shortcut: $link"
}
