# Installs everything Sgt. Splitter needs on Windows 11 with an NVIDIA or AMD graphics card.
# Requires Python 3.12. AMD needs driver 26.2.2 or newer, NVIDIA 580 or newer (560 for older cards).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Assert-Ok($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" } }

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
    Assert-Ok 'FFmpeg install'
    $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
if (-not (Test-Path .venv)) { py -3.12 -m venv .venv; Assert-Ok 'venv' }
$py = '.\.venv\Scripts\python.exe'

# Same choice as chooseNvidia in launcher/main.go
$nvidia = $null
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $nvidia = nvidia-smi --query-gpu=driver_version,compute_cap --format=csv,noheader | Select-Object -First 1
    if ($LASTEXITCODE -ne 0) { $nvidia = $null }
}
if ($nvidia) {
    $driver, $capability = $nvidia -split ',\s*'
    $driver = [int]($driver -split '\.')[0]
    $capability = [double]::Parse($capability, [cultureinfo]::InvariantCulture)
    if ($driver -ge 580 -and $capability -ge 7.5) { $cuda = 'cu130' }
    elseif ($driver -ge 560 -and $capability -lt 10) { $cuda = 'cu126' }
    else { throw "The NVIDIA driver ($driver) is too old. Update it from nvidia.com and run this again." }
    & $py -m pip install "torch==2.14.1+$cuda" "torchvision==0.29.1+$cuda" --extra-index-url "https://download.pytorch.org/whl/$cuda"
    Assert-Ok 'PyTorch install'
    $constraints = 'constraints-windows-nvidia.txt'
}
else {
    $base = 'https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1'
    & $py -m pip install --no-cache-dir `
        "$base/rocm_sdk_core-7.2.1-py3-none-win_amd64.whl" `
        "$base/rocm_sdk_devel-7.2.1-py3-none-win_amd64.whl" `
        "$base/rocm_sdk_libraries_custom-7.2.1-py3-none-win_amd64.whl" `
        "$base/rocm-7.2.1.tar.gz" `
        "$base/torch-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl" `
        "$base/torchaudio-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl" `
        "$base/torchvision-0.24.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl"
    Assert-Ok 'ROCm and PyTorch install'
    $constraints = 'constraints-windows-amd.txt'
}
& $py -m pip install -r requirements.txt -c $constraints
Assert-Ok 'App dependencies install'
& $py -m scripts.check_gpu
Assert-Ok 'GPU check'
