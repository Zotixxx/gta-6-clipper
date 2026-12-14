$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Refresh-ProcessPath {
    if (Get-Command refreshenv -ErrorAction SilentlyContinue) {
        refreshenv
    }

    $machinePath = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = (@($machinePath, $userPath, $env:Path) | Where-Object { $_ }) -join ";"
}

function Test-Python313 {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        return $false
    }

    & py -3.13 --version *> $null
    return $LASTEXITCODE -eq 0
}

if (-not (Test-Python313)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Python 3.13 is missing and winget is unavailable. Install Python 3.13, then rerun setup.ps1."
    }

    Write-Host "Installing Python 3.13..."
    & winget install --id Python.Python.3.13 -e --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "winget failed to install Python 3.13."
    }
    Refresh-ProcessPath

    if (-not (Test-Python313)) {
        throw "Python 3.13 was installed but the py launcher cannot find it. Restart PowerShell and rerun setup.ps1."
    }
}

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPython) {
    $venvVersion = & $venvPython --version 2>&1
    if ($LASTEXITCODE -ne 0 -or $venvVersion -notmatch "Python 3\.13\.") {
        throw "An existing .venv is not Python 3.13. Remove .venv manually, then rerun setup.ps1."
    }
    Write-Host "Using existing $venvVersion virtual environment."
}
else {
    Write-Host "Creating Python 3.13 virtual environment..."
    & py -3.13 -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create .venv with Python 3.13."
    }
}

Write-Host "Activating .venv and installing Python dependencies..."
. (Join-Path $PSScriptRoot ".venv\Scripts\Activate.ps1")
python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install requirements.txt."
}

Write-Host "Installing Chromium for the Instagram uploader..."
python -m playwright install chromium
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install Chromium for Playwright."
}

$missingFfmpeg = -not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or
    -not (Get-Command ffprobe -ErrorAction SilentlyContinue)
if ($missingFfmpeg) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "FFmpeg is missing and winget is unavailable. Install FFmpeg and add ffmpeg/ffprobe to PATH."
    }

    Write-Host "Installing FFmpeg..."
    & winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "winget failed to install FFmpeg."
    }
    Refresh-ProcessPath
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or
    -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    throw "FFmpeg was installed but ffmpeg/ffprobe are still not on PATH. Restart PowerShell and rerun setup.ps1."
}

Write-Host ""
Write-Host "Setup complete."
Write-Host "Set your DeepSeek key once using either method:"
Write-Host "  1. Create $PSScriptRoot\.env with: DEEPSEEK_API_KEY=sk-..."
Write-Host '  2. [System.Environment]::SetEnvironmentVariable("DEEPSEEK_API_KEY", "sk-...", "User")'
Write-Host "Then close and reopen PowerShell if you used the User environment variable."
Write-Host ""
Write-Host "Run the clipper:"
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host '  python .\main.py "<YouTube/Twitch URL or local video>"'
Write-Host "Ollama mode does not need a DeepSeek key, but Ollama must be installed and running locally."
