param([switch]$NoBrowser)
# ContractGuard 一键启动（本机网页界面）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Get-ListeningPids([int]$port) {
    $pids = @()
    try {
        $conns = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop)
        foreach ($c in $conns) { $pids += [int]$c.OwningProcess }
    } catch {
        $lines = netstat -ano | Select-String -Pattern (":$port\s+.*LISTENING")
        foreach ($l in $lines) {
            $parts = ($l.ToString().Trim() -split "\s+")
            if ($parts.Length -ge 5) { $pids += [int]$parts[-1] }
        }
    }
    return @($pids | Select-Object -Unique)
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

function Open-Browser([string]$url) {
    try {
        Start-Process $url
    } catch {
        try {
            Start-Process "cmd.exe" -ArgumentList @("/c", "start", "", $url) -WindowStyle Hidden
        } catch {
            Write-Host "[ContractGuard] 自动打开浏览器失败，请手动访问：$url" -ForegroundColor Yellow
        }
    }
}

if ((Get-ListeningPids 8501).Count -gt 0) {
    Write-Host "[ContractGuard] 网页服务已在运行（端口 8501），直接打开浏览器。" -ForegroundColor Yellow
    if (-not $NoBrowser) { Open-Browser "http://localhost:8501" }
    Write-Host "[ContractGuard] 地址：http://localhost:8501（本窗口可直接关闭，服务继续在后台运行）" -ForegroundColor Green
    exit 0
}

if (-not (Test-Path (Join-Path $root ".env"))) {
    Write-Host "[ContractGuard] 未找到 .env 文件。请先把 .env.example 复制为 .env 并填入 DEEPSEEK_API_KEY。" -ForegroundColor Red
    exit 1
}

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$streamlitArgs = @("run", "app/ui.py", "--server.port", "8501", "--server.address", "127.0.0.1", "--server.headless", "true", "--browser.gatherUsageStats", "false")
if (Test-Path $venvPy) {
    $exe = $venvPy
    $argList = @("-m", "streamlit") + $streamlitArgs
} else {
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uvCmd) {
        Write-Host "[ContractGuard] 没有找到 .venv 和 uv，请先在项目目录执行 uv sync。" -ForegroundColor Red
        exit 1
    }
    $exe = $uvCmd.Source
    $argList = @("run", "streamlit") + $streamlitArgs
}

Write-Host "[ContractGuard] 正在启动网页服务（首次启动约需几秒）..."
Start-Process -FilePath $exe -ArgumentList $argList -WorkingDirectory $root -WindowStyle Minimized | Out-Null

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    if (Test-HttpOk "http://127.0.0.1:8501/_stcore/health") { $ready = $true; break }
    Start-Sleep -Seconds 1
}

if (-not $ready) {
    Write-Host "[ContractGuard] 启动超时：请检查任务栏里最小化的 Streamlit 窗口是否有报错。" -ForegroundColor Red
    exit 1
}

if (-not $NoBrowser) { Open-Browser "http://localhost:8501" }
Write-Host "[ContractGuard] 已启动：http://localhost:8501（本窗口可直接关闭，服务继续在后台运行）" -ForegroundColor Green
Write-Host "[ContractGuard] 关闭服务请双击 stop.bat" -ForegroundColor Green
exit 0