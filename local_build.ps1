param(
    [switch]$SkipInstall,
    [switch]$TestsOnly
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

$PythonCandidates = @(
    (Join-Path $env:USERPROFILE 'AppData\Local\Programs\Python\Python311\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe')
)
$Python = $PythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $Python) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCommand -and $PythonCommand.Source -notlike '*WindowsApps*') {
        $Python = $PythonCommand.Source
    } else {
        throw 'Python 3.11 was not found. Install Python 3.11, then run this script again.'
    }
}

$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Host 'Creating project virtual environment...'
    & $Python -m venv (Join-Path $ProjectRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw "Python venv creation failed with exit code $LASTEXITCODE." }
}

if (-not $SkipInstall) {
    Write-Host 'Installing application and build dependencies...'
    & $VenvPython -m pip install -r (Join-Path $ProjectRoot 'requirements.txt') pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed with exit code $LASTEXITCODE." }
}

$SourceFiles = @(
    'app.py',
    'construction_queue.py',
    'cursor_calibration.py',
    'decision_engine.py',
    'knowledge_matcher.py',
    'ocr_benchmark.py',
    'ocr_geometry.py',
    'ocr_quality.py',
    'ocr_stability.py',
    'tooltip_observations.py',
    'town_state.py'
)
$SourceFiles += Get-ChildItem -LiteralPath (Join-Path $ProjectRoot 'tests') -Filter '*.py' -File |
    ForEach-Object { Join-Path 'tests' $_.Name }

Write-Host 'Checking Python syntax...'
& $VenvPython -m compileall -q @SourceFiles
if ($LASTEXITCODE -ne 0) { throw "Python syntax check failed with exit code $LASTEXITCODE." }

Write-Host 'Running unit tests...'
& $VenvPython -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "Unit tests failed with exit code $LASTEXITCODE." }

if (-not $TestsOnly) {
    Write-Host 'Building Windows application...'
    & $VenvPython -m PyInstaller --noconfirm --clean --windowed --name OstrivAIGovernor `
        --collect-all rapidocr --collect-all onnxruntime `
        --add-data 'knowledge_base.json;.' app.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }

    $Executable = Join-Path $ProjectRoot 'dist\OstrivAIGovernor\OstrivAIGovernor.exe'
    if (-not (Test-Path -LiteralPath $Executable)) {
        throw "Build completed without the expected executable: $Executable"
    }
    Write-Host "Build verified: $Executable"
}

Write-Host 'Local verification completed successfully.'



