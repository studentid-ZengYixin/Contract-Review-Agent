param([switch]$NoBrowser, [switch]$Build)
# ContractGuard Docker 一键启动（网页 8501 + API 8000）
#   默认：本地已有镜像 contractguard:latest 时直接启动容器（不重建，秒级）
#   -Build：强制重新构建镜像（改了代码 / 首次构建时使用；拉取基础镜像较慢）
#   -NoBrowser：启动后不自动打开浏览器
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Test-Docker {
    try {
        docker info *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Test-HttpOk([string]$url) {
    try {
        $req = [System.Net.HttpWebRequest]::Create($url)
        $req.Timeout = 2000
        $req.Proxy = $null
        $resp = $req.GetResponse()
        $code = [int]$resp.StatusCode
        $resp.Close()
        return ($code -eq 200)
    } catch {
        return $false
    }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "[ContractGuard] 未找到 docker 命令，请确认已安装并启动 Docker Desktop。" -ForegroundColor Red
    exit 1
}

if (-not (Test-Docker)) {
    Write-Host "[ContractGuard] Docker 引擎未运行，正在启动 Docker Desktop（最多等待 120 秒）..." -ForegroundColor Yellow
    $dd = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path $dd)) {
        Write-Host "[ContractGuard] 找不到 Docker Desktop.exe，请手动启动 Docker Desktop 后重试。" -ForegroundColor Red
        exit 1
    }
    Start-Process -FilePath $dd | Out-Null
    $ok = $false
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Docker) { $ok = $true; break }
    }
    if (-not $ok) {
        Write-Host "[ContractGuard] 等待 Docker 引擎启动超时，请手动打开 Docker Desktop 后重试。" -ForegroundColor Red
        exit 1
    }
}

$hasImage = $false
try {
    docker image inspect contractguard:latest *> $null
    $hasImage = ($LASTEXITCODE -eq 0)
} catch {
    $hasImage = $false
}

if ($Build -or -not $hasImage) {
    Write-Host "[ContractGuard] 正在构建并启动容器（docker compose up -d --build，首次构建或网络较慢时可能需要几分钟）..."
    & docker compose up -d --build
} else {
    Write-Host "[ContractGuard] 检测到本地镜像 contractguard:latest，直接启动容器（不重建）..."
    Write-Host "[ContractGuard] 提示：修改了代码需要重建镜像时，请运行 docker-start.bat -Build"
    & docker compose up -d --no-build
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ContractGuard] docker compose 启动失败，请查看上面的错误信息。" -ForegroundColor Red
    exit 1
}

$webOk = $false
$apiOk = $false
for ($i = 0; $i -lt 120; $i++) {
    if (-not $webOk) { $webOk = Test-HttpOk "http://127.0.0.1:8501/_stcore/health" }
    if (-not $apiOk) { $apiOk = Test-HttpOk "http://127.0.0.1:8000/healthz" }
    if ($webOk -and $apiOk) { break }
    Start-Sleep -Seconds 1
}

if ($webOk) {
    if (-not $NoBrowser) { Start-Process "http://localhost:8501" }
    Write-Host "[ContractGuard] 已启动：网页 http://localhost:8501 · API 文档 http://localhost:8000/docs" -ForegroundColor Green
} else {
    Write-Host "[ContractGuard] 容器已启动，但网页健康检查未在 120 秒内通过，可运行 docker compose logs 查看原因。" -ForegroundColor Yellow
}
if (-not $apiOk) {
    Write-Host "[ContractGuard] 提示：API 健康检查未通过，可运行 docker compose logs api 查看。" -ForegroundColor Yellow
}
Write-Host "[ContractGuard] 关闭容器请双击 docker-stop.bat" -ForegroundColor Green
exit 0