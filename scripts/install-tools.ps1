# Installs skillcheck and every scanner it can drive, each in its own isolated environment.
# Run from the skillcheck folder:  powershell -ExecutionPolicy Bypass -File scripts\install-tools.ps1
$ErrorActionPreference = "Stop"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv..."
    powershell -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

# skillcheck itself
uv tool install --force `
    --python 3.13 `
    (Resolve-Path "$PSScriptRoot\..").Path

# The scanners (their dependencies conflict, so each gets its own environment)
uv tool install --upgrade cisco-ai-skill-scanner
uv tool install --upgrade --python 3.13 skillspector
uv tool install --upgrade skillguard-cli
uv tool install --upgrade skillscan
uv tool install --upgrade skills-ref
uv tool install --upgrade --python 3.13 skillevaluator

uv tool update-shell
Write-Host "`nDone. Open a new terminal and run:  skillcheck tools"
