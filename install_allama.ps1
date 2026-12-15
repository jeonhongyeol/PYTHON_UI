# Install Ollama and Qwen 3.5 4B under D:\Allama. The service listens only on 127.0.0.1.
$ErrorActionPreference = "Stop"
$Root = "D:\Allama"
$App = Join-Path $Root "app"
$Models = Join-Path $Root "models"
$Setup = Join-Path $Root "OllamaSetup.exe"
$HostAddress = "127.0.0.1:11434"
$Model = "qwen3.5:4b"

function Find-Ollama {
    $local = Get-ChildItem $App -Filter "ollama.exe" -Recurse -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty FullName
    if ($local) { return $local }
    $command = Get-Command ollama -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    return $null
}

if (-not (Test-Path "D:\")) { throw "D: 드라이브를 찾을 수 없습니다." }
New-Item -ItemType Directory -Force -Path $Root, $App, $Models | Out-Null
Start-Transcript -Path (Join-Path $Root "install.log") -Append | Out-Null
try {
    $env:OLLAMA_HOST = $HostAddress
    $env:OLLAMA_MODELS = $Models
    [Environment]::SetEnvironmentVariable("OLLAMA_HOST", $HostAddress, "User")
    [Environment]::SetEnvironmentVariable("OLLAMA_MODELS", $Models, "User")

    $ollama = Find-Ollama
    if (-not $ollama) {
        Write-Host "Ollama 설치 파일을 받는 중입니다."
        Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $Setup
        $signature = Get-AuthenticodeSignature $Setup
        $subject = ""
        if ($signature.SignerCertificate) { $subject = $signature.SignerCertificate.Subject }
        if ($signature.Status -ne "Valid" -or $subject -notmatch "O=Ollama Inc\.") {
            throw "Ollama 설치 파일의 서명이 올바르지 않아 실행하지 않습니다."
        }
        $arguments = "/VERYSILENT /NORESTART /SUPPRESSMSGBOXES /DIR=`"$App`""
        $install = Start-Process -FilePath $Setup -ArgumentList $arguments -Wait -PassThru
        if ($install.ExitCode -ne 0) { throw "Ollama 설치가 실패했습니다. 코드 $($install.ExitCode)" }
        $ollama = Find-Ollama
        if (-not $ollama) { throw "D:\Allama\app 에서 ollama.exe를 찾지 못했습니다." }
    }

    $ready = $false
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/version" -TimeoutSec 3 | Out-Null
        $ready = $true
    } catch { $ready = $false }
    if (-not $ready) {
        Start-Process -FilePath $ollama -ArgumentList "serve" -WorkingDirectory $App -WindowStyle Hidden
        foreach ($try in 1..60) {
            try {
                Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/version" -TimeoutSec 2 | Out-Null
                $ready = $true
                break
            } catch { Start-Sleep -Seconds 1 }
        }
    }
    if (-not $ready) { throw "127.0.0.1:11434 에서 Ollama가 시작되지 않았습니다." }

    $installed = & $ollama list
    if ($installed -notmatch [regex]::Escape($Model)) {
        Write-Host "Qwen 3.5 4B 모델을 D:\Allama\models 로 받는 중입니다."
        & $ollama pull $Model
        if ($LASTEXITCODE -ne 0) { throw "모델 다운로드가 실패했습니다." }
    }
    Write-Host "로컬 모델이 준비되었습니다. 질문은 127.0.0.1로만 전달됩니다."
} finally {
    Stop-Transcript | Out-Null
}
